"""PromptTemplate ORM 模型 —— 提示词模板 DB 存储。"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class PromptTemplate(Base):
    """提示词模板 —— 含 system prompt、few-shot 示例和变量定义。"""

    __tablename__ = "prompt_templates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(Text, default="")
    version: Mapped[str | None] = mapped_column(String(16), default="1.0")
    type: Mapped[str | None] = mapped_column(String(32), default="system")
    system_prompt: Mapped[str | None] = mapped_column(Text, default="")
    few_shots = mapped_column(JSON, default=list)
    variables = mapped_column(JSON, default=list)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<PromptTemplate {self.name!r} v{self.version}>"
