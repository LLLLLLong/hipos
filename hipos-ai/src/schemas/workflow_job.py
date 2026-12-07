"""远程任务上下文请求模型。"""

import uuid
from typing import Any

from pydantic import BaseModel, Field


class WorkflowJobCreate(BaseModel):
    """登记一次远程任务：job_id → 后续回调工作流 + 业务上下文。"""

    job_id: str = Field(min_length=1, max_length=64, description="远程任务唯一 ID")
    workflow_id: uuid.UUID = Field(description="回调到达后要执行的后续工作流 ID")
    context: dict[str, Any] = Field(
        default_factory=dict, description="业务上下文快照，回调时合并进工作流入参"
    )
    parent_execution_id: uuid.UUID | None = Field(
        default=None, description="触发方执行记录 ID（可选，便于反查触发链路）"
    )
