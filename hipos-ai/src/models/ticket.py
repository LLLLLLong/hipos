"""工单 ORM 模型 —— 工单生命周期状态机 + 人机协同闭环的主数据源。"""
import secrets
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


def _gen_ticket_no() -> str:
    """生成工单号：TK-年月日-6位随机码（24bit 熵），如 TK-20260816-A3B2C4。"""
    return f"TK-{datetime.now().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"


class Ticket(Base):
    """工单 —— 状态机 new/triaged/in_progress/pending_human/resolved/closed。"""

    __tablename__ = "tickets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticket_no: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True, default=_gen_ticket_no
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    priority: Mapped[str | None] = mapped_column(String(16), default="medium")
    status: Mapped[str | None] = mapped_column(String(16), default="new")
    assignee: Mapped[str | None] = mapped_column(String(64), nullable=True)
    external_ticket_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    sla_deadline: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Ticket {self.ticket_no!r} {self.status!r}>"
