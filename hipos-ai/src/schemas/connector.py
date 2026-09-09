"""连接器相关请求模型。"""

import json
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# 动作入参允许的类型（params_schema 中 type 字段的合法取值，服务端 6 型轻量校验同源）
_PARAM_TYPES = {"string", "int", "float", "bool", "array", "object"}
_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

# 回调结果上限（JSON 序列化后），防撑爆 response_payload 列
_MAX_CALLBACK_RESULT = 1024 * 1024


class ConnectorCreate(BaseModel):
    """创建连接器请求体。"""

    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=1024)
    type: str = Field(default="webhook", max_length=16)
    base_url: str = Field(min_length=1, max_length=512)
    auth_type: str = Field(default="none", max_length=16)
    auth_config: dict[str, Any] = Field(default_factory=dict)
    field_map: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True


class ConnectorUpdate(BaseModel):
    """更新连接器请求体（字段可选）。"""

    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1024)
    type: str | None = Field(default=None, max_length=16)
    base_url: str | None = Field(default=None, min_length=1, max_length=512)
    auth_type: str | None = Field(default=None, max_length=16)
    auth_config: dict[str, Any] | None = None
    field_map: dict[str, Any] | None = None
    is_active: bool | None = None


class ConnectorActionCreate(BaseModel):
    """创建连接器动作请求体（业务动作目录）。"""

    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=1024)
    method: str = Field(default="POST", max_length=8)
    path: str = Field(default="", max_length=512)
    params_schema: list[dict[str, Any]] = Field(default_factory=list)
    danger: Literal["read", "write", "destructive"] = "read"
    idempotent: bool = False
    output_fields: list[str] | None = None
    is_active: bool = True

    @field_validator("method")
    @classmethod
    def _check_method(cls, value: str) -> str:
        """方法限白名单，非法输入报固定消息。"""
        if value.upper() not in _METHODS:
            raise ValueError("方法仅支持 GET/POST/PUT/PATCH/DELETE")
        return value.upper()

    @field_validator("params_schema")
    @classmethod
    def _check_params_schema(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """参数定义校验：每项须有非空 name，type 在 6 型白名单内。"""
        for item in value:
            if not str(item.get("name") or "").strip():
                raise ValueError("参数名不能为空")
            if item.get("type") not in _PARAM_TYPES:
                raise ValueError("参数类型仅支持 string/int/float/bool/array/object")
        return value


class ConnectorActionUpdate(BaseModel):
    """更新连接器动作请求体（字段可选，复用 Create 的字段级校验）。"""

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=1024)
    method: str | None = Field(default=None, max_length=8)
    path: str | None = Field(default=None, max_length=512)
    params_schema: list[dict[str, Any]] | None = None
    danger: Literal["read", "write", "destructive"] | None = None
    idempotent: bool | None = None
    output_fields: list[str] | None = None
    is_active: bool | None = None

    @field_validator("method", "params_schema")
    @classmethod
    def _check(cls, value: Any) -> Any:
        """method 白名单 / params_schema 结构校验（与 Create 同规，None 跳过）。"""
        if value is None:
            return value
        if isinstance(value, str):
            if value.upper() not in _METHODS:
                raise ValueError("方法仅支持 GET/POST/PUT/PATCH/DELETE")
            return value.upper()
        for item in value:
            if not str(item.get("name") or "").strip():
                raise ValueError("参数名不能为空")
            if item.get("type") not in _PARAM_TYPES:
                raise ValueError("参数类型仅支持 string/int/float/bool/array/object")
        return value


class ConnectorGrantCreate(BaseModel):
    """流程动作授权请求体：为某流程放行指定危险级上限的动作。"""

    workflow_id: uuid.UUID
    max_danger: Literal["read", "write", "destructive"] = "write"


class CallbackRequest(BaseModel):
    """外部系统异步回调请求体 —— callback_token 验证调用归属。"""

    callback_token: str = Field(min_length=1, max_length=64)
    result: dict[str, Any] | str | None = None
    status: Literal["success", "failed"] = "success"

    @field_validator("result")
    @classmethod
    def _limit_result_size(cls, value: dict[str, Any] | str | None) -> dict[str, Any] | str | None:
        """限制回调结果 JSON 序列化大小，防超长结果撑爆 response_payload 列。"""
        if value is None:
            return value
        size = len(value) if isinstance(value, str) else len(json.dumps(value))
        if size > _MAX_CALLBACK_RESULT:
            raise ValueError("回调结果过大")
        return value
