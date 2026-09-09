"""API Key 管理。

GET    /api/v1/api-keys           → 列出
POST   /api/v1/api-keys           → 创建（返回完整密钥，仅此一次）
PATCH  /api/v1/api-keys/{id}/scopes → 更新权限范围（scope 可编辑，密钥不变）
DELETE /api/v1/api-keys/{id}      → 吊销
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_optional_user, validate_scopes
from src.crud.api_key_repository import ApiKeyRepository
from src.infra.database import get_db
from src.models.user import User
from src.schemas.api_key import (
    ApiKeyCreate,
    ApiKeyListItem,
    ApiKeyResponse,
)
from src.schemas.scopes import ScopesUpdate

router = APIRouter(prefix="/api-keys", tags=["api-keys"])
_AUTH = Depends(get_optional_user)


def _hash(raw: str) -> str:
    """对原始密钥字符串做 SHA-256 哈希。

    Args:
        raw: 原始密钥字符串。

    Returns:
        str: 64 字符十六进制哈希摘要。
    """
    return hashlib.sha256(raw.encode()).hexdigest()


def _require_user(user: User | None) -> User:
    """断言用户已登录，否则抛出 401。

    Args:
        user: 当前请求用户，允许为 None。

    Returns:
        User: 非 None 的 User 实例。

    Raises:
        HTTPException: 401 当 user 为 None 时。
    """
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


@router.get("", response_model=list[ApiKeyListItem])
async def list_keys(db: AsyncSession = Depends(get_db),
                    _user: User | None = _AUTH) -> list[ApiKeyListItem]:
    """GET /api/v1/api-keys → 列出当前用户的所有 API Key（不含完整密钥）。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（需要认证）。

    Returns:
        list[ApiKeyListItem]: API Key 列表（id/name/key_prefix/scopes/is_active/
        expires_at/last_used_at/created_at）。
    """
    user = _require_user(_user)  # mypy-safe: Depends passes kwargs
    keys = await ApiKeyRepository(db).list_by_user(user.id)
    return [ApiKeyListItem(id=str(k.id), name=k.name,
                           key_prefix=k.key_prefix,
                           scopes=k.scopes,  # type: ignore[arg-type]  # Column[str] 实例值为 str
                           # Column[bool] 实例值为 bool
                           is_active=k.is_active,  # type: ignore[arg-type]
                           expires_at=k.expires_at,
                           last_used_at=k.last_used_at,
                           # Column[datetime] 实例值为 datetime
                           created_at=k.created_at)  # type: ignore[arg-type]
            for k in keys]


@router.post("", response_model=ApiKeyResponse, status_code=201)
async def create_key(data: ApiKeyCreate, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> ApiKeyResponse:
    """POST /api/v1/api-keys → 创建 API Key（返回完整密钥，仅此一次可见）。

    强制要求登录，Key 归属当前登录用户；随机生成密钥，
    仅返回完整原始密钥一次，之后无法再次查看。

    Args:
        data: 创建请求体（name/scopes/expires_days）。
        db: 数据库异步会话。
        user: 当前登录用户（必须认证）。

    Returns:
        ApiKeyResponse: 含完整原始密钥的响应，状态码 201。
    """
    validate_scopes(data.scopes)
    raw_key = f"hipos-{secrets.token_urlsafe(24)}"
    key_hash = _hash(raw_key)

    api_key = await ApiKeyRepository(db).create(
        user.id, data.name, key_hash, raw_key[:8], data.scopes,
        datetime.utcnow() + timedelta(days=data.expires_days) if data.expires_days else None,
    )
    return ApiKeyResponse(
        id=str(api_key.id), name=data.name, key=raw_key,
        key_prefix=api_key.key_prefix,
        scopes=data.scopes,
        expires_at=api_key.expires_at,
        created_at=api_key.created_at,  # type: ignore[arg-type]  # Column[datetime] 实例值为 datetime
    )


@router.patch("/{key_id}/scopes")
async def update_key_scopes(
    key_id: uuid.UUID,
    data: ScopesUpdate,
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> dict[str, str]:
    """PATCH /api/v1/api-keys/{id}/scopes → 更新 Key 权限范围（密钥/过期不变）。

    scope 可编辑：密钥泄露后无需删重建，仅收紧/放开 scope 白名单即生效
    （下个请求认证即按新 scope 判定）。与 create 同 validate_scopes 校验。

    Args:
        key_id: API Key UUID。
        data: 新 scopes（* 或 resource:action 逗号分隔）。
        db: 数据库异步会话。
        user: 当前登录用户。

    Returns:
        {"id", "scopes"} 更新后的结果。

    Raises:
        HTTPException: 401 未登录；400 scope 格式非法；404 Key 不存在；403 非所有者。
    """
    current_user = _require_user(user)
    validate_scopes(data.scopes)
    repo = ApiKeyRepository(db)
    key = await repo.get_by_id(key_id)
    if not key:
        raise HTTPException(status_code=404, detail="API Key 不存在")
    if key.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权操作")
    updated = await repo.update_scopes(key, data.scopes)
    return {"id": str(updated.id), "scopes": updated.scopes or ""}


@router.delete("/{key_id}", status_code=204)
async def revoke_key(key_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                      user: User | None = _AUTH) -> None:
    """DELETE /api/v1/api-keys/{key_id} → 吊销 API Key（软删除）。

    Args:
        key_id: API Key 的 UUID。
        db: 数据库异步会话。
        user: 当前登录用户（需要认证且为 Key 所有者）。

    Returns:
        None: 成功返回 204，无响应体。

    Raises:
        HTTPException: 404 当 Key 不存在时；403 当非所有者操作时；401 当未登录时。
    """
    current_user = _require_user(user)
    repo = ApiKeyRepository(db)
    key = await repo.get_by_id(key_id)
    if not key:
        raise HTTPException(status_code=404, detail="API Key 不存在")
    if key.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="无权操作")
    await repo.revoke(key)
