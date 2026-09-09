"""用户管理相关请求/响应模型。"""

import re

from pydantic import BaseModel, EmailStr, Field, field_validator

from src.core.security import validate_password_strength

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _pw(v: str) -> str:
    """复用密码复杂度校验。"""
    validate_password_strength(v)
    return v


class CreateUserRequest(BaseModel):
    """创建用户请求体。"""

    username: str = Field(min_length=2, max_length=64)
    email: str = Field(max_length=128)
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(default="", max_length=128)
    role: str = Field(default="user", max_length=32)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        """校验密码复杂度（与注册共用同一规则）。"""
        return _pw(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        """非空邮箱按正则校验格式，格式错误拒绝。"""
        if v and not _EMAIL_RE.fullmatch(v):
            raise ValueError("邮箱格式不正确")
        return v


class UpdateUserRequest(BaseModel):
    """更新用户请求体（字段可选，密码变更走复杂度校验）。"""

    full_name: str | None = Field(None, max_length=128)
    email: str | None = Field(None, max_length=128)
    password: str | None = Field(None, min_length=8, max_length=128)
    is_active: bool | None = None

    @field_validator("password")
    @classmethod
    def _password(cls, v: str | None) -> str | None:
        """可选密码：非 None 时校验复杂度，None（不修改）直接透传。"""
        if v is not None:
            return _pw(v)
        return v


class UpdateProfileRequest(BaseModel):
    """当前用户资料更新 —— email 走 EmailStr 校验 + 唯一性预检。"""

    name: str | None = Field(None, max_length=128)
    email: EmailStr | None = None


class ImportUserItem(BaseModel):
    """批量导入中的单用户条目。"""

    username: str = Field(min_length=1, max_length=64)
    email: str = Field(default="", max_length=128)
    password: str = Field(min_length=8, max_length=128)  # 必填，禁止默认弱口令
    full_name: str = Field(default="", max_length=128)
    role: str = Field(default="user", max_length=32)

    @field_validator("password")
    @classmethod
    def _password(cls, v: str) -> str:
        """校验密码复杂度（与注册共用同一规则）。"""
        return _pw(v)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        """非空邮箱按正则校验格式，格式错误拒绝。"""
        if v and not _EMAIL_RE.fullmatch(v):
            raise ValueError("邮箱格式不正确")
        return v


class ImportUsersRequest(BaseModel):
    """批量导入用户请求体（≤500 条）。"""

    users: list[ImportUserItem] = Field(max_length=500)
