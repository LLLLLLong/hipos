"""提示词相关请求模型。"""

from pydantic import BaseModel, Field


class PromptShot(BaseModel):
    """提示词 few-shot 示例（一组 user/assistant 对话）。"""

    user: str = ""
    assistant: str = ""


class PromptData(BaseModel):
    """提示词模板数据（system prompt + few-shot + 变量）。"""

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=255)
    version: str = Field(default="1.0")
    type: str = Field(default="system")
    system_prompt: str = Field(default="", alias="system")
    few_shots: list[PromptShot] = Field(default_factory=list)
    variables: list[str] = Field(default_factory=list)
    is_active: bool = True


class ImportRequest(BaseModel):
    """提示词批量导入请求体（YAML/Markdown 原文）。"""

    yaml: str = Field(default="")
