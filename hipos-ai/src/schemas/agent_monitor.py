"""智能体监控（Agent Monitor）相关请求模型。"""

from typing import Any

from pydantic import BaseModel, Field


class CreateAgentRequest(BaseModel):
    """创建智能体请求体。"""

    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=255)
    model: str = Field(default="deepseek-v4-flash")
    tools: list[str] = Field(default_factory=list)
    icon: str = Field(default="A", max_length=2)
    gradient: str = Field(default="#557fff,#0043ad", max_length=32)
    flow_definition: dict[str, Any] | None = None


class UpdateAgentRequest(BaseModel):
    """更新智能体请求体（字段可选）。"""

    name: str | None = Field(None, max_length=64)
    description: str | None = Field(None, max_length=255)
    model: str | None = None
    tools: list[str] | None = None
    icon: str | None = Field(None, max_length=2)
    gradient: str | None = Field(None, max_length=32)
    flow_definition: dict[str, Any] | None = None  # None=ReAct模式，非None=流程编辑器模式


class RunAgentRequest(BaseModel):
    """执行智能体请求体（可覆盖默认工具/模型/温度等）。"""

    user_input: str = Field(min_length=1, max_length=4000)
    tools: list[str] | None = None        # 覆盖 Agent 默认工具
    model: str | None = None              # 覆盖 Agent 默认模型
    temperature: float | None = Field(None, ge=0.0, le=2.0)
    max_iterations: int | None = Field(None, ge=1, le=50)
