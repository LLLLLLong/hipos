"""工具执行记录模型 —— ReAct 工具实际激活（发起一次调用）落一条，只写不改。

供「今日工具调用分布/累计」统计使用；tool_name 冗余存储免 join（工具清单演进后旧记录仍可读）。
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class ToolExecution(Base):
    """工具执行事件 —— 单次工具发起调用一条不可变记录。

    source 取实际执行上下文："chat"=聊天深度分析 / "agent"=Agent run /
    "workflow"=工作流 agent 节点；task_id 关联 AgentState.task_id（agent run 有归因时存）。
    """

    __tablename__ = "tool_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False)  # "chat" | "agent" | "workflow"
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<ToolExecution {self.id} {self.tool_name} {self.source}>"
