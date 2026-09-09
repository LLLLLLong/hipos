"""假外部系统（mock）相关请求模型。"""

from pydantic import BaseModel, Field


class TicketCreate(BaseModel):
    """假工单系统开单请求体（mock 外部系统）。"""

    subject: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=32)
    priority: str = Field(default="medium", max_length=16)
    user_info: str = Field(default="", max_length=200)
    content: str = Field(default="", max_length=2000)


class TicketStatusUpdate(BaseModel):
    """假工单系统更新状态请求体。"""

    status: str = Field(min_length=1, max_length=32)
