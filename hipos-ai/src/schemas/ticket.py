"""工单相关请求模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class TicketCreate(BaseModel):
    """开单请求体（支持幂等键与 SLA 截止时间）。"""

    subject: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=32)
    priority: str = Field(default="medium", max_length=16)
    user_info: str = Field(default="", max_length=200)
    idempotency_key: str | None = Field(
        None, max_length=64, description="幂等键：同 key 重复开单返回同一工单"
    )
    sla_deadline: datetime | None = Field(
        None, description="SLA 截止时间；缺省按优先级自动计算"
    )


class TicketStatusUpdate(BaseModel):
    """工单状态更新请求体。"""

    status: str = Field(min_length=1, max_length=32)
