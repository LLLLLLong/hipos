"""WorkflowJobContext ORM 模型 —— 远程任务与回调后续流程的上下文关联表。

方案二（Webhook 回调 + 新工作流）下，本表承担“job_id → 后续流程 + 业务上下文”的
关联职责：远程任务触发时登记，回调到达后由 webhook-trigger 按 job_id 取回上下文、
合并进回调 body，再执行后续工作流。
"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class WorkflowJobContext(Base):
    """远程任务上下文 —— 一次远程调度任务对应一行，job_id 全局唯一。"""

    __tablename__ = "workflow_job_contexts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("work_flows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # 触发方执行记录（可选）：用于从后续回调反查触发链路
    parent_execution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    # 业务上下文快照：回调时与 callback body 合并（body 优先）
    context = mapped_column(JSON, default=dict)
    # pending / success / failed / awaiting
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    callback_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_callback_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<WorkflowJobContext {self.job_id!r} {self.status!r}>"
