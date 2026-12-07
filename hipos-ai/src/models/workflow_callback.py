"""WorkflowCallback ORM 模型 —— connector 节点等待远程回调的挂起记录。

只保存 token 的 sha256，不保存 raw token；状态机：
pending → received → resuming → resumed / failed / timeout。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class WorkflowCallback(Base):
    """一次远程回调等待记录 —— 同一执行同一节点只允许一条。"""

    __tablename__ = "workflow_callbacks"
    __table_args__ = (
        UniqueConstraint(
            "execution_id", "node_id", name="uq_workflow_callbacks_execution_node"
        ),
        Index("ix_workflow_callbacks_status_expires", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("work_flows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    node_id: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # pending / received / resuming / resumed / failed / timeout
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    # 远程回调声明的结果：success / failed
    result_status: Mapped[str] = mapped_column(
        String(16), default="success", nullable=False
    )
    payload = mapped_column(JSON, nullable=True)
    ref: Mapped[str] = mapped_column(String(64), default="callback_payload")
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    callback_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_callback_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<WorkflowCallback {self.id} {self.status}>"
