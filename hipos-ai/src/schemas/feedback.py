"""反馈相关请求模型。"""

from uuid import UUID

from pydantic import BaseModel, Field


class FeedbackCreate(BaseModel):
    """提交对话反馈请求体（like/dislike + 可附评语）。"""

    message_id: UUID | None = None
    conversation_id: UUID | None = None
    rating: str = Field(pattern="^(like|dislike)$")
    comment: str = Field(default="", max_length=500)
    category: str = Field(default="", max_length=32)
