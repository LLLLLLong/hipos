"""系统设置相关请求模型。"""

from pydantic import BaseModel, Field


class SettingsUpdate(BaseModel):
    """系统设置更新请求体（字段可选，null 表示不修改）。"""

    app_name: str | None = Field(None, max_length=64)
    default_model: str | None = Field(None, max_length=128)
    max_context_length: int | None = Field(None, ge=1024, le=262144)
    stream_enabled: bool | None = None
    temperature: float | None = Field(None, ge=0.0, le=2.0)
    rate_limit_per_min: int | None = Field(None, ge=1, le=10000)
    guard_injection: bool | None = None
    guard_mask: bool | None = None
    audit_enabled: bool | None = None
    # 会话级成本预算上限（美元）：null 不改 / 0 关闭 / >0 启用
    chat_budget_per_session: float | None = Field(None, ge=0, description="会话成本预算上限")
