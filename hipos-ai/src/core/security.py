"""JWT 认证 + 密码哈希 + Token 吊销黑名单 + 密码强度校验。"""

import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
from jose import JWTError, jwt  # type: ignore[import-untyped]

from src.core.config import settings
from src.core.token_blacklist import is_blacklisted

# JWT 声明常量：iss/aud 固定，nbf 取签发时刻
_JWT_ISSUER = "hipos"
_JWT_AUDIENCE = "hipos"


def hash_password(password: str) -> str:
    """使用 bcrypt 对明文密码加盐哈希。

    Args:
        password: 明文密码。

    Returns:
        str: bcrypt 哈希字符串（内置随机盐，可直接入库）。
    """
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文密码是否与已存 bcrypt 哈希匹配。

    Args:
        plain: 待校验的明文密码。
        hashed: 数据库中存储的 bcrypt 哈希值。

    Returns:
        bool: 匹配返回 True，否则返回 False。
    """
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_token(user_id: str, roles: list[str]) -> str:
    """签发 JWT 访问令牌。

    载荷含 sub/roles/iss/aud/nbf/iat/exp/jti；有效期由
    settings.jwt_expire_minutes 决定，iss/aud 固定为 "hipos"，
    jti 为随机短摘要，用于黑名单吊销（见 decode_token）。

    Args:
        user_id: 用户 UUID 字符串，写入 sub 声明。
        roles: 用户角色名列表，写入 roles 声明。

    Returns:
        str: JWT 字符串。
    """
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {
        "sub": user_id,
        "roles": roles,
        "iss": _JWT_ISSUER,
        "aud": _JWT_AUDIENCE,
        "nbf": now,
        "iat": now,
        "exp": expire,
        "jti": hashlib.sha256(uuid.uuid4().hex.encode()).hexdigest()[:16],
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)  # type: ignore[no-any-return]


def decode_token(token: str) -> dict[str, Any]:
    """校验并解析 JWT 令牌。

    依次校验签名、算法、aud/iss 声明；过期或签名无效抛 JWTError
    （由调用方转 401）。若载荷含 jti 且已进黑名单，同样抛 JWTError。

    Args:
        token: JWT 字符串。

    Returns:
        dict: 解析后的 payload（含 sub、roles、exp 等声明）。

    Raises:
        JWTError: 签名/过期/aud/iss 不合法，或令牌已被吊销时。
    """
    payload = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        audience=_JWT_AUDIENCE,
        issuer=_JWT_ISSUER,
    )
    jti = payload.get("jti", "")
    if jti and is_blacklisted(jti):
        raise JWTError("Token 已被吊销")
    return payload  # type: ignore[no-any-return]


# ── 密码强度 ───────────────────────────────────────────

# 常用弱口令黑名单
WEAK_PASSWORDS = {
    "123456", "12345678", "123456789", "1234567890", "123123", "111111", "000000",
    "password", "password1", "qwerty", "qwerty123", "abc123", "abc123456",
    "admin123", "admin888", "123qwe", "iloveyou", "welcome", "monkey",
    "dragon", "sunshine", "princess", "football", "letmein", "666666", "a123456",
}


def validate_password_strength(password: str) -> None:
    """校验密码复杂度：四类字符至少三类 + 不在弱口令黑名单。不合格抛 ValueError。

    供注册/改密/管理员重置密码/批量导入统一复用。
    """
    if password.lower() in WEAK_PASSWORDS:
        raise ValueError("密码过于常见，请更换")
    classes = sum(
        1
        for pattern in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]")
        if re.search(pattern, password)
    )
    if classes < 3:
        raise ValueError("密码需包含大写字母、小写字母、数字、符号中的至少三类")
