"""Agent 服务账户相关请求/响应模型。"""

from pydantic import BaseModel, Field


class ServiceAccountCreate(BaseModel):
    """创建服务账户请求体（含权限 scopes）。"""

    name: str = Field(min_length=1, max_length=128)
    # agent run 收口联动：默认含 agent:write（与 models/deps 同串归拢，勿单独改）
    scopes: str = Field(default="conversation:read,chat:write,agent:write")
    description: str = Field(default="", max_length=512)


class ServiceAccountResponse(BaseModel):
    """服务账户创建响应体（含仅此一次的完整密钥）。"""

    id: str
    name: str
    key: str
    key_prefix: str
    scopes: str
    created_at: str
    message: str = "请立即保存此密钥，之后无法再次查看"


class ServiceAccountListItem(BaseModel):
    """服务账户列表项（只回显密钥前缀，不回显完整密钥）。"""

    id: str
    name: str
    key_prefix: str
    scopes: str
    is_active: bool
    created_at: str | None
