"""Agent 运行相关请求/响应模型。"""

from typing import Any

from pydantic import BaseModel, Field

from src.core.guardrails import MAX_INPUT_LENGTH


class AgentRunRequest(BaseModel):
    """Agent 运行请求体。"""

    input: str = Field(
        min_length=1,
        max_length=MAX_INPUT_LENGTH,
        description="用户输入/任务描述",
    )
    system_prompt: str = Field(
        default="",
        max_length=MAX_INPUT_LENGTH,
        description="系统提示词（可选）",
    )
    model: str | None = Field(None, description="指定模型，不传用默认")


class AgentRunResponse(BaseModel):
    """Agent 运行响应体。"""

    output: str
    model: str
    iterations: int = 0
    trace: list[dict[str, Any]] = Field(default_factory=list, description="Agent 执行步骤轨迹")
