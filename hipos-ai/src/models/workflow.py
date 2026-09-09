"""Workflow ORM 模型 —— 流程定义，独立于 Agent。"""
import secrets
import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


def _gen_code() -> str:
    """生成流程编号：WF-年月日-4位随机码，如 WF-20250811-A3B2。"""
    return f"WF-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(2).upper()}"


class Workflow(Base):
    """流程定义 —— 一个可独立管理、可执行的流程。"""

    __tablename__ = "work_flows"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(
        String(20), unique=True, nullable=False, index=True, default=_gen_code
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, default="")
    flow_definition = mapped_column(JSON, default=None)
    status: Mapped[str | None] = mapped_column(String(16), default="draft")
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Workflow {self.name!r}>"
