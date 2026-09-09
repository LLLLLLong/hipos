"""对话相关请求/响应模型。"""

from typing import Any, Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    """单条消息。"""

    role: Literal["user", "assistant", "system"] = Field(
        description="消息角色：user / assistant / system"
    )
    content: str = Field(
        default="", max_length=65536, description="消息内容"
    )


class ChatRequest(BaseModel):
    """对话请求。"""

    model_config = {"extra": "ignore"}

    messages: list[ChatMessage] = Field(
        default_factory=list,
        max_length=100,
        description="对话消息列表，最后一条为当前用户输入",
    )
    model: str | None = Field(None, description="指定模型，不传则使用默认模型")
    temperature: float | None = Field(
        None, ge=0.0, le=2.0, description="采样温度"
    )
    max_tokens: int | None = Field(
        None, gt=0, le=8192, description="最大生成 token 数"
    )
    conversation_id: str | None = Field(
        None, description="关联的对话 ID"
    )
    skill_variables: dict[str, dict[str, str]] | None = Field(
        None, description="@技能名 → {变量名: 填值}，用于渲染技能 system_prompt"
    )
    agent_mode: bool = Field(
        default=False, description="是否启用 Agent 模式（ReAct 工具循环分析数据）"
    )
    attachments: list[str] = Field(
        default_factory=list,
        description="已上传文档 ID 列表，agent 模式下复制原始文件到沙箱工作区",
    )


class ChatResponse(BaseModel):
    """一次性对话响应。"""

    role: str = "assistant"
    content: str
    reasoning_content: str | None = Field(
        None, description="DeepSeek-R1 思考链内容，普通模型为 null"
    )
    budget: dict[str, Any] | None = Field(
        None, description="会话预算状态（预算关/无会话时为 null）"
    )
