"""客服对话相关请求模型。"""

import uuid

from pydantic import BaseModel, Field


class CustomerServiceChatRequest(BaseModel):
    """客服对话请求体。"""

    conversation_id: uuid.UUID | None = Field(
        None, description="对话 ID，缺省则新建对话"
    )
    message: str = Field(min_length=1, max_length=2000, description="用户消息")
    idempotency_key: str | None = Field(
        None, max_length=64, description="幂等键：透传客服工单工作流，供开单节点去重"
    )
