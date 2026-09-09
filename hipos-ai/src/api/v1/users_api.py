"""用户管理 API.

GET    /api/v1/users/me              → 当前用户资料
PUT    /api/v1/users/me              → 更新个人资料
GET    /api/v1/users                 → 用户列表（分页+搜索）
GET    /api/v1/users/stats           → 用户统计
POST   /api/v1/users                 → 创建用户
PUT    /api/v1/users/{id}            → 编辑用户
PUT    /api/v1/users/{id}/roles      → 角色分配
DELETE /api/v1/users/{id}            → 删除用户
POST   /api/v1/users/{id}/reset-password → 重置密码
POST   /api/v1/users/import          → 批量导入
"""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_optional_user, require_permission
from src.core.codegen import generate_biz_code
from src.core.pagination import paginate
from src.core.permission_cache import refresh_permissions
from src.core.security import hash_password, validate_password_strength
from src.core.time_utils import start_of_today
from src.core.token_refresh import revoke_user_tokens
from src.crud.user_repository import UserRepository
from src.infra.database import get_db
from src.models.user import User
from src.schemas.user import (
    CreateUserRequest,
    ImportUsersRequest,
    UpdateProfileRequest,
    UpdateUserRequest,
)

router = APIRouter(prefix="/users", tags=["users"])
_AUTH = Depends(get_optional_user)
_PERM_READ = Depends(require_permission("user", "read"))
_PERM_WRITE = Depends(require_permission("user", "write"))


# ── 工具 ───────────────────────────────────────────────

def _is_admin(user: User) -> bool:
    """操作者是否拥有 admin 角色。"""
    return any(r.name.lower() == "admin" for r in (user.roles or []))


def _guard_admin_target(u: User) -> None:
    """管理操作禁止针对内置 admin 用户（防锁定/接管）。"""
    if u.username.lower() == "admin":
        raise HTTPException(status_code=403, detail="不能操作 admin 用户")


def _grant_admin_check(operator: User, role_names: Any) -> None:
    """授予 admin 角色仅限操作者本人已是 admin。"""
    if any(str(r).lower() == "admin" for r in role_names) and not _is_admin(operator):
        raise HTTPException(status_code=403, detail="仅管理员可授予 admin 角色")


def _row(u: User) -> dict[str, Any]:
    """将 User ORM 对象序列化为管理列表行字典。"""
    roles = [r.name for r in (u.roles or []) if hasattr(r, "name")]
    return {"id": str(u.id), "code": u.code or "",
            "username": u.username, "email": u.email or "",
            "full_name": u.full_name or "", "roles": roles,
            "role_label": roles[0] if roles else "user",
            "is_active": bool(u.is_active),
            "created_at": u.created_at.isoformat() if u.created_at else ""}


def _profile(u: User) -> dict[str, Any]:
    """将 User ORM 对象序列化为当前用户资料概览字典。"""
    return {"name": u.full_name or u.username, "userid": str(u.id), "email": u.email}


async def _get(db: AsyncSession, user_id: str) -> User:
    """按 ID 查询用户，非法 ID 或不存在均抛 404。"""
    try:
        uid = UUID(user_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="用户不存在") from None
    u = await UserRepository(db).get_by_id(uid)
    if not u:
        raise HTTPException(status_code=404, detail="用户不存在")
    return u

# ── me ─────────────────────────────────────────────────

@router.get("/me")
async def get_profile(user: User | None = _AUTH) -> dict[str, Any]:
    """[GET /api/v1/users/me] 返回当前登录用户的个人资料。需认证。"""
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return _profile(user)


@router.put("/me")
async def update_profile(data: UpdateProfileRequest, db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> dict[str, Any]:
    """[PUT /api/v1/users/me] 更新当前用户资料（name、email）。

    email 走 EmailStr 校验；换邮箱前预检唯一性，冲突返回 409。
    """
    if data.name is not None:
        user.full_name = data.name
    if data.email is not None and data.email != user.email:
        exists = await UserRepository(db).get_by_email(data.email, exclude_id=user.id)
        if exists:
            raise HTTPException(status_code=409, detail="邮箱已被占用")
        user.email = data.email
    await db.flush()
    return _profile(user)

# ── 列表 + 统计 ────────────────────────────────────────

@router.get("")
async def list_users(db: AsyncSession = Depends(get_db), _user: User = _PERM_READ,
                     search: str | None = None, page: int = Query(1, ge=1),
                     page_size: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    """[GET /api/v1/users] 用户列表（分页 + 搜索）。需 user:read 权限。"""
    users, total = await UserRepository(db).list_with_roles(
        search, (page - 1) * page_size, page_size
    )
    return paginate([_row(u) for u in users], total, page, page_size)


@router.get("/stats")
async def user_stats(db: AsyncSession = Depends(get_db),
                     _user: User = _PERM_READ) -> dict[str, Any]:
    """[GET /api/v1/users/stats] 用户统计（总数/活跃/今日新增）。需 user:read。"""
    return await UserRepository(db).stats(start_of_today())

# ── CRUD ───────────────────────────────────────────────

@router.post("", status_code=201)
async def create_user(data: CreateUserRequest, db: AsyncSession = Depends(get_db),
                      operator: User = _PERM_WRITE) -> dict[str, Any]:
    """[POST /api/v1/users] 创建新用户。用户名/邮箱重复 409；授予 admin 仅限管理员。"""
    repo = UserRepository(db)
    if await repo.get_by_username(data.username):
        raise HTTPException(status_code=409, detail="用户名已存在")
    if data.email and await repo.get_by_email(data.email):
        raise HTTPException(status_code=409, detail="邮箱已被占用")
    _grant_admin_check(operator, [data.role])

    u = await repo.create(
        data.username, data.email, hash_password(data.password),
        generate_biz_code("USR"), data.full_name,
    )
    await repo.assign_role(u, data.role)
    return _row(await repo.get_with_roles(u.id))


@router.put("/{user_id}")
async def update_user(user_id: str, data: UpdateUserRequest, db: AsyncSession = Depends(get_db),
                      operator: User = _PERM_WRITE) -> dict[str, Any]:
    """[PUT /api/v1/users/{id}] 编辑用户信息。admin 用户禁止操作；禁止禁用自己。"""
    u = await _get(db, user_id)
    _guard_admin_target(u)
    if data.is_active is False and u.id == operator.id:
        raise HTTPException(status_code=400, detail="不能禁用自己")
    if data.email is not None and data.email != u.email:
        exists = await UserRepository(db).get_by_email(data.email, exclude_id=u.id)
        if exists:
            raise HTTPException(status_code=409, detail="邮箱已被占用")
        u.email = data.email
    for k in ("full_name", "is_active"):
        if (v := getattr(data, k)) is not None:
            setattr(u, k, v)
    if data.password:
        u.hashed_password = hash_password(data.password)
    await db.flush()
    return _row(await UserRepository(db).get_with_roles(u.id))


@router.put("/{user_id}/roles")
async def assign_roles(user_id: str, body: dict[str, Any], db: AsyncSession = Depends(get_db),
                       operator: User = _PERM_WRITE) -> dict[str, Any]:
    """[PUT /api/v1/users/{id}/roles] 分配角色（admin 保护）。"""
    u = await _get(db, user_id)
    _guard_admin_target(u)
    role_names = body.get("roles", [])
    if not isinstance(role_names, list):
        raise HTTPException(status_code=400, detail="roles 必须是数组")
    _grant_admin_check(operator, role_names)

    await UserRepository(db).replace_roles(u, role_names)
    await refresh_permissions(db)
    return _row(await UserRepository(db).get_with_roles(u.id))


@router.delete("/{user_id}")
async def delete_user(user_id: str, db: AsyncSession = Depends(get_db),
                      operator: User = _PERM_WRITE) -> dict[str, Any]:
    """[DELETE /api/v1/users/{id}] 删除用户。admin 用户与自身不可删除。"""
    u = await _get(db, user_id)
    _guard_admin_target(u)
    if u.id == operator.id:
        raise HTTPException(status_code=403, detail="不能删除自己")
    await UserRepository(db).delete(u)
    return {"deleted": True, "id": user_id}


@router.post("/{user_id}/reset-password")
async def reset_password(user_id: str, body: dict[str, Any], db: AsyncSession = Depends(get_db),
                         _user: User = _PERM_WRITE) -> dict[str, Any]:
    """[POST /api/v1/users/{id}/reset-password] 重置密码（admin 保护）。"""
    u = await _get(db, user_id)
    _guard_admin_target(u)
    pw = body.get("password", "")
    try:
        validate_password_strength(pw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    u.hashed_password = hash_password(pw)
    await revoke_user_tokens(db, u.id)
    await db.flush()
    return {"reset": True, "id": user_id}

# ── 批量导入 ──────────────────────────────────────────

@router.post("/import", status_code=201)
async def import_users(data: ImportUsersRequest, db: AsyncSession = Depends(get_db),
                       operator: User = _PERM_WRITE) -> dict[str, Any]:
    """[POST /api/v1/users/import] 批量导入用户。授予 admin 角色仅限管理员。"""
    _grant_admin_check(operator, [it.role for it in data.users])
    repo = UserRepository(db)
    exist = await repo.existing_usernames([it.username for it in data.users])
    created = 0
    for it in data.users:
        if it.username in exist:
            continue
        u = await repo.create(
            it.username, it.email or f"{it.username}@example.com",
            hash_password(it.password), generate_biz_code("USR"),
            it.full_name or it.username,
        )
        await repo.assign_role(u, it.role)
        created += 1
    return {"created": created, "skipped": len(data.users) - created}
