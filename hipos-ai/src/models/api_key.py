"""API Key ORM 模型 —— 支持过期时间 + 权限范围。"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class ApiKey(Base):
    """API Key —— 供 SDK/CLI 通过 Bearer Token 调用。"""

    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False, default="Default")
    key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # 用于 UI 显示 "sk-****a1b2"，历史数据可达 12+
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    scopes: Mapped[str | None] = mapped_column(String(512), default="*")  # 逗号分隔权限范围
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())

    user = relationship("User", back_populates="api_keys")

    def is_expired(self) -> bool:
        """判断 API Key 是否已过期。

        Returns:
            bool: 未设置过期时间返回 False；超过 expires_at 返回 True。
        """
        if not self.expires_at:
            return False
        return datetime.utcnow() > self.expires_at
