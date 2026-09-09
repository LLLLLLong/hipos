"""Agent 服务账户管理 API。

POST   /api/v1/service-accounts          → 创建服务账户
GET    /api/v1/service-accounts          → 列出
PATCH  /api/v1/service-accounts/{id}/scopes → 更新权限范围（scope 可编辑，密钥不变）
DELETE /api/v1/service-accounts/{id}     → 吊销
"""

import hashlib
import secrets
import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, validate_scopes
from src.crud.service_account_repository import ServiceAccountRepository
from src.infra.database import get_db
from src.models.user import User
from src.schemas.scopes import ScopesUpdate
from src.schemas.service_account import (
    ServiceAccountCreate,
    ServiceAccountListItem,
    ServiceAccountResponse,
)

router = APIRouter(prefix="/service-accounts", tags=["service-accounts"])


def _scope_covered(scope: str, owner_perms: set[str]) -> bool:
    """scope 是否被 owner 权限覆盖：精确 / resource:* / 超级通配 *。"""
    if scope == "*":
        return "*" in owner_perms or "*:*" in owner_perms
    resource, _, _ = scope.partition(":")
    for p in owner_perms:
        if p in ("*", "*:*"):
            return True
        if p == scope:
            return True
        if p.endswith(":*") and p[:-2] == resource:
            return True
    return False


def _resolve_scopes(requested: str, owner_perms: set[str]) -> str:
    """SA scopes 必须 ⊆ owner 权限；'*' 与 owner RBAC 取交集。"""
    validate_scopes(requested)  # 拒绝无 action 的 scope（如 conversation），需 resource:action 格式
    scopes = [s.strip() for s in requested.split(",") if s.strip()]
    if not scopes:
        raise HTTPException(status_code=400, detail="scopes 不能为空")
    if "*" in owner_perms or "*:*" in owner_perms:
        return requested  # 超级权限所有者可授予任意范围
    if scopes == ["*"]:
        concrete = sorted(p for p in owner_perms if ":" in p and not p.endswith(":*"))
        if not concrete:
            raise HTTPException(status_code=403, detail="当前用户无任何可授权的权限")
        return ",".join(concrete)
    invalid = [s for s in scopes if not _scope_covered(s, owner_perms)]
    if invalid:
        raise HTTPException(status_code=403, detail=f"权限超出所有者范围: {', '.join(invalid)}")
    return requested


@router.post("", response_model=ServiceAccountResponse, status_code=201)
async def create_service_account(data: ServiceAccountCreate, db: AsyncSession = Depends(get_db),
                                  user: User = Depends(get_current_user)) -> ServiceAccountResponse:
    """POST /api/v1/service-accounts → 创建 Agent 服务账户（返回完整密钥，仅此一次可见）。

    随机生成 hipos-sa- 前缀密钥，密钥哈希存储，原始密钥仅返回一次。
    scopes 不得超过当前用户（owner）的 RBAC 权限范围。

    Args:
        data: 创建请求体（name/scopes/description）。
        db: 数据库异步会话。
        user: 当前登录用户（需要认证）。

    Returns:
        ServiceAccountResponse: 含完整原始密钥的响应，状态码 201。
    """
    owner_perms = {p.code for r in (user.roles or []) for p in (r.permissions or []) if p}
    effective_scopes = _resolve_scopes(data.scopes, owner_perms)

    raw_key = f"hipos-sa-{secrets.token_urlsafe(24)}"
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()

    account = await ServiceAccountRepository(db).create(
        user.id, data.name, key_hash, raw_key[:15], effective_scopes,
        data.description,
    )
    return ServiceAccountResponse(id=str(account.id), name=data.name, key=raw_key,
                                  key_prefix=account.key_prefix,
                                  scopes=effective_scopes,
                                  created_at=str(account.created_at))


@router.get("", response_model=list[ServiceAccountListItem])
async def list_service_accounts(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[ServiceAccountListItem]:
    """GET /api/v1/service-accounts → 列出当前用户所有活跃的服务账户（不含密钥）。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户（需要认证）。

    Returns:
        list[ServiceAccountListItem]: 服务账户列表（id/name/key_prefix/scopes/
        is_active/created_at）。
    """
    accounts = await ServiceAccountRepository(db).list_by_owner(user.id)
    return [ServiceAccountListItem(id=str(a.id), name=a.name,
                                   key_prefix=a.key_prefix,
                                   scopes=a.scopes or "",
                                   # Column[bool] 实例值为 bool
                                   is_active=a.is_active,  # type: ignore[arg-type]
                                   created_at=str(a.created_at) if a.created_at else None)
            for a in accounts]


@router.patch("/{account_id}/scopes")
async def update_service_account_scopes(
    account_id: uuid.UUID,
    data: ScopesUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    """PATCH /api/v1/service-accounts/{id}/scopes → 更新服务账户权限范围。

    scope 可编辑（密钥不变）；与 create 同走 _resolve_scopes（新 scope 须
    ⊆ owner 权限范围，越界 403）。

    Args:
        account_id: 服务账户 UUID。
        data: 新 scopes（resource:action 逗号分隔）。
        db: 数据库异步会话。
        user: 当前登录用户（须为账户 owner）。

    Returns:
        {"id", "scopes"} 更新后的结果（scopes 可能经交集/展开）。

    Raises:
        HTTPException: 403 scope 超出 owner 范围；404 账户不存在或非所有者。
    """
    owner_perms = {p.code for r in (user.roles or []) for p in (r.permissions or []) if p}
    effective = _resolve_scopes(data.scopes, owner_perms)
    repo = ServiceAccountRepository(db)
    account = await repo.get_by_id(account_id)
    if not account or account.owner_id != user.id:
        raise HTTPException(status_code=404, detail="服务账户不存在")
    updated = await repo.update_scopes(account, effective)
    return {"id": str(updated.id), "scopes": updated.scopes or ""}


@router.delete("/{account_id}", status_code=204)
async def revoke_service_account(account_id: uuid.UUID, db: AsyncSession = Depends(get_db),
                                  user: User = Depends(get_current_user)) -> None:
    """DELETE /api/v1/service-accounts/{account_id} → 吊销服务账户（软删除）。

    Args:
        account_id: 服务账户 UUID。
        db: 数据库异步会话。
        user: 当前登录用户（需要认证且为账户所有者）。

    Returns:
        None: 成功返回 204，无响应体。

    Raises:
        HTTPException: 404 当账户不存在或不属于当前用户时。
    """
    repo = ServiceAccountRepository(db)
    account = await repo.get_by_id(account_id)
    if not account or account.owner_id != user.id:
        raise HTTPException(status_code=404, detail="服务账户不存在")
    await repo.revoke(account)
