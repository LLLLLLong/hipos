"""Agent 服务账户模型 —— AI Agent 的独立身份凭证。

服务账户的权限严格继承并限制在其授权用户（owner）的权限范围内。
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class AgentServiceAccount(Base):
    """Agent 服务账户 —— 每个 Agent 拥有独立的凭证和权限集。"""

    __tablename__ = "agent_service_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    api_key_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # 'hipos-sa-' 前缀实际 15 字符
    key_prefix: Mapped[str] = mapped_column(String(32), nullable=False)
    # 逗号分隔权限（默认含 agent:write；与 schemas/deps 同串归拢勿单独改）
    scopes: Mapped[str | None] = mapped_column(
        Text, default="conversation:read,chat:write,agent:write"
    )
    is_active: Mapped[bool | None] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(String(512))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)

    owner = relationship("User")
