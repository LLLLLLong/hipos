"""工具执行记录 crud —— 埋点写 + 统计读（tool_executions 表）。

写方（react_agent 工具发起 / workflow agent 节点）与读方（agent monitor tools-usage）
跨层复用，集中在此避免各处重复 add/count 拼装。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.tool_execution import ToolExecution


async def log_tool_executions(
    db: AsyncSession,
    hits: list[dict[str, Any]],
) -> None:
    """批量写工具执行事件（一次 ReAct 轮可能并行调用多个工具）。

    Args:
        db: 数据库会话（flush 不 commit，随调用方事务提交）。
        hits: 每项 {"tool_name": str, "source": "chat"|"agent"|"workflow",
              "task_id": str|None, "user_id": UUID|None}。
    """
    db.add_all([
        ToolExecution(
            tool_name=h["tool_name"],
            source=h["source"],
            task_id=h.get("task_id"),
            user_id=h.get("user_id"),
        )
        for h in hits
    ])
    await db.flush()


async def count_tool_executions_by_tool(
    db: AsyncSession,
    *,
    since: datetime | None = None,
    user_id: uuid.UUID | None = None,
) -> dict[str, int]:
    """各工具执行累计计数（按 tool_name 分组）。

    Args:
        db: 数据库会话。
        since: 起始时间（naive UTC），None 表示全量累计。
        user_id: 归属用户 UUID，None 表示全站。

    Returns:
        dict: {tool_name: 执行记录数}，无记录返回空 dict。
    """
    q = select(ToolExecution.tool_name, func.count(ToolExecution.id))
    if since is not None:
        q = q.where(ToolExecution.created_at >= since)
    if user_id is not None:
        q = q.where(ToolExecution.user_id == user_id)
    q = q.group_by(ToolExecution.tool_name)
    return {name: int(count) for name, count in (await db.execute(q)).all()}
