"""认证相关请求/响应模型。"""

from pydantic import BaseModel, EmailStr, Field, field_validator

from src.core.security import validate_password_strength


class LoginRequest(BaseModel):
    """登录请求体。"""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)  # 防超大口令 DoS
    # 记住我：True=持久 Cookie（默认，兼容不带该字段的旧客户端）；False=会话级，关浏览器即失效
    remember: bool = True


class RegisterRequest(BaseModel):
    """注册请求体。"""

    username: str = Field(min_length=3, max_length=64)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(None, max_length=128)

    @field_validator("password")
    @classmethod
    def _password_strength(cls, v: str) -> str:
        """校验注册密码强度（长度 + 复杂度，不满足抛校验错误）。"""
        validate_password_strength(v)
        return v


class ChangePasswordRequest(BaseModel):
    """修改密码请求体。"""

    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _new_password_strength(cls, v: str) -> str:
        """校验新密码强度（与注册共用同一复杂度规则）。"""
        validate_password_strength(v)
        return v


class AuthResponse(BaseModel):
    """登录/注册/当前用户响应体。"""

    user_id: str
    username: str
    email: str
    full_name: str | None = None
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    # 交付强制改密：True 时前端应引导跳改密页；改密成功前业务端点被后端拦截
    must_change_password: bool = False
