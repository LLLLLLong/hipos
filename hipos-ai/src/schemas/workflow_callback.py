"""远程回调请求模型。"""

from typing import Any, Literal

from pydantic import BaseModel, Field


class WorkflowCallbackRequest(BaseModel):
    """外部系统回调 connector 等待节点的请求体。"""

    callback_token: str = Field(min_length=1, max_length=128, description="节点下发的回调 token")
    status: Literal["success", "failed"] = Field(
        default="success", description="远程任务执行结果"
    )
    result: Any = Field(default=None, description="回调 payload，注入到节点的 callback_ref 变量")
    event_id: str | None = Field(
        default=None, max_length=64, description="可选幂等键（重复回调由状态机去重）"
    )
