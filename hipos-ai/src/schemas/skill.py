"""技能管理相关请求模型。"""

from typing import Any, Literal

from pydantic import BaseModel, Field


class CreateSkillRequest(BaseModel):
    """创建技能请求体。"""

    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=255)
    when_to_use: str = Field(default="", max_length=2000, description="适用场景摘要")
    type: Literal["system", "fewshot", "tool"] = "system"
    system_prompt: str = Field(default="", max_length=50000)
    variables: list[dict[str, Any]] = Field(default_factory=list)
    few_shots: list[dict[str, Any]] = Field(default_factory=list)
