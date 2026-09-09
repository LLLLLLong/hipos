"""技能模型 —— DB 主存储（唯一事实源，可导出 SKILL.md）。"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, func
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class Skill(Base):
    """已注册的技能元数据。DB 为唯一事实源，导出/回退可序列化为 SKILL.md。"""

    __tablename__ = "skills"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    skill_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    author: Mapped[str | None] = mapped_column(String(128), default="")
    description: Mapped[str | None] = mapped_column(Text, default="")
    when_to_use: Mapped[str | None] = mapped_column(Text, default="")
    type: Mapped[str | None] = mapped_column(String(32), default="system")
    system_prompt: Mapped[str | None] = mapped_column(Text, default="")
    is_installed: Mapped[bool | None] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    variables = mapped_column(JSON, default=list)
    few_shots = mapped_column(JSON, default=list)
    tags = mapped_column(JSON, default=list)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )
