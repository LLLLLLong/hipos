"""User ORM 模型 —— 用户账号与认证。

所有模型遵循 PRD 13.2.5 规范：
- 表名复数 snake_case
- 主键统一 UUID
- 时间戳使用 server_default / onupdate
- 外键和常用查询字段添加索引
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class User(Base):
    """用户账号与认证信息。"""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(128))
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    # 交付安全默认：seed 以默认口令建档时置 True → 首登改密前拦截业务端点
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    # 关联
    conversations = relationship(
        "Conversation", back_populates="user", cascade="all, delete-orphan"
    )
    roles = relationship("Role", secondary="user_roles", back_populates="users")
    api_keys = relationship("ApiKey", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<User {self.username!r} ({self.email!r})>"
