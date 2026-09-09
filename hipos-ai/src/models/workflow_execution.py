"""工作流执行日志模型 —— 每次执行落一条不可变记录，供审计/调试/追溯/成本展示。

带 cost/total_tokens 列：执行完成时按 workflow_execution_id 聚合 token_usage
（成功调用）回写，供执行历史/成本读侧免 join 展示。
"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class WorkflowExecution(Base):
    """工作流执行日志 —— 记录单次执行的入参/输出/步骤，只写不改（完成时一次性写终态）。"""

    __tablename__ = "workflow_executions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_flows.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="success")
    inputs = mapped_column(JSON, default=dict)
    output: Mapped[str | None] = mapped_column(Text, default="")
    steps = mapped_column(JSON, default=list)
    duration_ms: Mapped[int | None] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 人工断点（awaiting）：resume_state 存挂起现场 checkpoint（续跑种子）；
    # pending_info 存 awaiting 节点元数据（mode/prompt/ref，供前端挂起卡片）。终态回写后清空。
    resume_state = mapped_column(JSON, nullable=True, default=None)
    pending_info = mapped_column(JSON, nullable=True, default=None)
    # 独立用量：本执行成功 LLM 调用的 token/成本聚合回写（历史行/无 usage 记 0）
    total_tokens: Mapped[int | None] = mapped_column(Integer, default=0)
    cost_estimate: Mapped[float | None] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<WorkflowExecution {self.id} {self.status}>"
