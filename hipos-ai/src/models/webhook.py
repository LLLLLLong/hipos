"""Webhook 模型 —— 用户注册的回调配置，存 DB。"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class Webhook(Base):
    """用户 Webhook 配置 —— 回调 url / 订阅事件 / 签名密钥。"""

    __tablename__ = "webhooks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    events = mapped_column(JSON, default=list)
    secret: Mapped[str | None] = mapped_column(String(256), default="")
    description: Mapped[str | None] = mapped_column(String(256), default="")
    active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Webhook {self.url!r}>"
