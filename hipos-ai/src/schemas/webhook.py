"""Webhook 相关请求/响应模型。"""

from pydantic import BaseModel, Field


class WebhookCreate(BaseModel):
    """注册 webhook 请求体（url 仅限 http/https）。"""

    url: str = Field(pattern=r"^https?://", max_length=512)
    events: list[str] = Field(
        min_length=1, max_length=50,
        default=["chat.completed", "agent.completed"],
    )
    secret: str = Field(default="", max_length=256)
    description: str = Field(default="", max_length=256)


