"""模型网关相关请求/响应模型。"""

import ipaddress
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator


def _validate_api_base_url(value: str) -> str:
    """校验自定义模型 base_url。

    空串允许（表示用 provider 默认地址）；非空必须 https 公网地址——
    拒绝 http（防 API Key 明文泄露）与环回/内网 IP 字面量（防 SSRF）。
    域名不做 DNS 解析拦截，交由网关连接时处理。
    """
    if not value:
        return value
    parsed = urlparse(value)
    if parsed.scheme not in ("https",):
        raise ValueError("base_url 仅支持 https://（避免明文传输 API Key）")
    host = (parsed.hostname or "").lower()
    if not host or host in {"localhost", "0.0.0.0"}:
        raise ValueError("base_url 禁止指向本机地址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return value  # 域名：不做 DNS 解析，交由网关连接时校验
    if ip.is_private or ip.is_loopback or ip.is_link_local \
            or ip.is_unspecified or ip.is_multicast:
        raise ValueError("base_url 禁止指向内网地址")
    return value


class CustomModelCreate(BaseModel):
    """创建自定义模型请求体。"""

    id: str = Field(..., description="模型唯一标识")
    name: str = Field(..., description="显示名称")
    provider: str = Field(default="custom")
    api_base_url: str = Field(default="")
    api_key: str = Field(default="", description="API 密钥")
    priority: int = Field(default=1, ge=1)
    is_active: bool = Field(default=True)
    context_window: int = Field(default=0, ge=0)
    pricing: str = Field(default="")

    @field_validator("api_base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        """校验自定义模型 base_url（https 公网，防明文泄露与 SSRF）。"""
        return _validate_api_base_url(value)


class CustomModelUpdate(BaseModel):
    """更新自定义模型请求体（字段可选）。"""

    name: str | None = None
    provider: str | None = None
    api_base_url: str | None = None
    api_key: str | None = None
    priority: int | None = None
    is_active: bool | None = None
    context_window: int | None = None
    pricing: str | None = None

    @field_validator("api_base_url")
    @classmethod
    def _check_base_url(cls, value: str | None) -> str | None:
        """校验自定义模型 base_url；None（不修改该字段）时直接透传。"""
        if value is None:
            return value
        return _validate_api_base_url(value)


class CustomModelOut(BaseModel):
    """自定义模型响应。"""

    id: str
    code: str = ""
    name: str
    provider: str
    api_base_url: str
    api_key_masked: str  # 脱敏后的 key（如 "sk-***"）
    priority: int
    is_active: bool
    context_window: int
    pricing: str
    is_custom: bool = True


class RouteConfigUpdate(BaseModel):
    """网关路由配置更新请求体（字段可选）。"""

    smart_route: bool | None = None
    failover: bool | None = None
    route_rules: dict[str, Any] | None = None
    fallback_chain: dict[str, Any] | None = None
    model_pricing: dict[str, Any] | None = None
    latency_threshold_ms: int | None = None
    experiment: dict[str, Any] | None = None


class TestModelRequest(BaseModel):
    """模型连通性测试请求体。"""

    model: str = "deepseek-v4-flash"
    prompt: str = "Hello, 请用一句话介绍你自己。"
