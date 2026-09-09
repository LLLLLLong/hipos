"""Agent 状态持久化模型 —— 保存 Agent 执行上下文，支持中断恢复。"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class AgentState(Base):
    """Agent 执行状态 —— 保存 Checkpoint 以便恢复中断的对话/任务。"""

    __tablename__ = "agent_states"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    task_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    # running/completed/failed/paused
    status: Mapped[str | None] = mapped_column(String(16), default="running")
    messages: Mapped[str | None] = mapped_column(Text, default="[]")  # JSON 序列化的完整对话历史
    checkpoint: Mapped[str | None] = mapped_column(Text, nullable=True)  # 中间状态快照
    result: Mapped[str | None] = mapped_column(Text, nullable=True)  # 最终输出
    error: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    iterations: Mapped[int | None] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    user = relationship("User")

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<AgentState {self.task_id!r} ({self.status})>"
