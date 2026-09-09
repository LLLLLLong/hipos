"""反馈系统模型 —— 用户对 AI 回答的评价 + 优化闭环。"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base

# ── 反馈枚举（提交端与质量聚合端同源；category=null 语义 = "未分类"，展示层呈现） ──
RATING_LIKE = "like"
RATING_DISLIKE = "dislike"
RATINGS = (RATING_LIKE, RATING_DISLIKE)
CATEGORY_HALLUCINATION = "hallucination"
CATEGORY_UNHELPFUL = "unhelpful"
CATEGORY_INACCURATE = "inaccurate"
CATEGORY_OTHER = "other"
CATEGORIES = (
    CATEGORY_HALLUCINATION,
    CATEGORY_UNHELPFUL,
    CATEGORY_INACCURATE,
    CATEGORY_OTHER,
)


class Feedback(Base):
    """用户反馈 —— 对某条 AI 回复的评分和建议。"""

    __tablename__ = "feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    rating: Mapped[str] = mapped_column(String(8), nullable=False)  # like / dislike
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)        # 用户修改建议
    # 分类枚举见上方 CATEGORIES 常量（null 视为"未分类"）
    category: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resolved: Mapped[bool | None] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())

    user = relationship("User")
