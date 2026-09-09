"""对话管理相关请求模型。"""

from pydantic import BaseModel, Field


class ConversationCreate(BaseModel):
    """创建对话请求。"""

    title: str = Field(default="新对话", max_length=255)


class ConversationUpdate(BaseModel):
    """更新对话请求。"""

    title: str | None = Field(None, max_length=255)
    is_pinned: bool | None = None
