"""登录尝试限流 ORM 模型 —— 无 Redis 环境下用 DB 实现登录限流。

key 为 IP 或用户名（如 login_user:admin / register_ip:1.2.3.4），
failed_count 累计失败/尝试次数，达到阈值后 locked_until 锁定至截止时间。
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class LoginAttempt(Base):
    """登录/注册/刷新限流记录。"""

    __tablename__ = "login_attempts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )
