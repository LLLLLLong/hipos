"""API Key 管理相关请求/响应模型。"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ApiKeyCreate(BaseModel):
    """创建 API Key 请求。"""

    name: str = Field(default="Default", max_length=128)
    scopes: str = Field(default="*")
    expires_days: int | None = Field(None, ge=1, le=365)


class ApiKeyResponse(BaseModel):
    """API Key 响应 —— 仅创建时返回完整密钥。"""

    id: str
    name: str
    key: str          # 完整密钥，仅此一次
    key_prefix: str
    scopes: str
    expires_at: datetime | None
    created_at: datetime
    message: str = "请立即保存此密钥，之后无法再次查看"

    model_config = ConfigDict(from_attributes=True)


class ApiKeyListItem(BaseModel):
    """API Key 列表项 —— 不包含密钥。"""

    id: str
    name: str
    key_prefix: str
    scopes: str
    is_active: bool
    expires_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
