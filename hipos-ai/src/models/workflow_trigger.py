"""WorkflowTrigger ORM 模型 —— 通用状态变更事件源规则。"""
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class WorkflowTrigger(Base):
    """状态变更触发规则 —— 状态变更 → 触发目标流程，纯通用，不含业务语义。"""

    __tablename__ = "workflow_triggers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trigger_type: Mapped[str] = mapped_column(String(32), nullable=False, default="status_change")
    source_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_status: Mapped[str] = mapped_column(String(32), nullable=False)
    target_workflow: Mapped[str] = mapped_column(String(128), nullable=False)
    param_mapping = mapped_column(JSON, default=dict)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return (
            f"<WorkflowTrigger {self.source_type}:{self.source_status} "
            f"-> {self.target_workflow}>"
        )
