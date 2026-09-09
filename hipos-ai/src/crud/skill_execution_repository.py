"""技能执行记录 crud —— 埋点写 + 统计读（skill_executions 表）。

写方（chat 注入 / workflow agent 节点）与读方（skills stats / dashboard overview）
跨层复用，集中在此避免各处重复 add/count 拼装。
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.skill_execution import SkillExecution


async def log_skill_executions(
    db: AsyncSession,
    hits: list[dict[str, Any]],
) -> None:
    """批量写技能执行事件（一条消息可能命中多个技能）。

    Args:
        db: 数据库会话（flush 不 commit，随调用方事务提交）。
        hits: 每项 {"skill_id": str, "code": str, "source": "chat"|"workflow",
              "user_id": UUID|None}。
    """
    db.add_all([
        SkillExecution(
            skill_id=h["skill_id"],
            code=h.get("code") or "",
            source=h["source"],
            user_id=h.get("user_id"),
        )
        for h in hits
    ])
    await db.flush()


async def count_skill_executions(
    db: AsyncSession,
    *,
    since: datetime | None = None,
    user_id: uuid.UUID | None = None,
) -> int:
    """技能执行累计计数（since 起算可选；user_id 过滤可选）。

    Args:
        db: 数据库会话。
        since: 起始时间（naive UTC），None 表示全量累计。
        user_id: 归属用户 UUID，None 表示全站。

    Returns:
        int: 命中执行记录数。
    """
    q = select(func.count(SkillExecution.id))
    if since is not None:
        q = q.where(SkillExecution.created_at >= since)
    if user_id is not None:
        q = q.where(SkillExecution.user_id == user_id)
    return int((await db.execute(q)).scalar() or 0)
