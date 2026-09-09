"""权限管理 API —— 角色 CRUD + 权限矩阵 + 审计日志。

GET    /api/v1/permissions             → 权限矩阵（角色 x 权限）
GET    /api/v1/permissions/cache       → 缓存状态
POST   /api/v1/permissions/refresh     → 刷新缓存（热加载）
GET    /api/v1/permissions/roles       → 角色列表（含权限 + 用户数）
POST   /api/v1/permissions/roles       → 创建角色
PUT    /api/v1/permissions/roles/{id}  → 编辑角色
PUT    /api/v1/permissions/roles/{id}/permissions → 分配权限
DELETE /api/v1/permissions/roles/{id}  → 删除角色
GET    /api/v1/permissions/logs        → 最近操作日志
GET    /api/v1/permissions/summary     → 统计概览
"""

import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import require_permission
from src.core.codegen import generate_biz_code
from src.core.permission_cache import _cache, refresh_permissions
from src.infra.database import get_db
from src.models.audit_log import AuditLog
from src.models.menu import Menu
from src.models.rbac import Permission, Role, RolePermission, UserRole
from src.models.user import User
from src.schemas.permission import CreateRoleRequest

router = APIRouter(prefix="/permissions", tags=["permissions"])
_PERM_READ = Depends(require_permission("user", "read"))
_PERM_WRITE = Depends(require_permission("user", "write"))

# ── 角色查询 ───────────────────────────────────────────

@router.get("/roles")
async def list_roles(db: AsyncSession = Depends(get_db),
                     _user: User = _PERM_READ) -> list[dict[str, Any]]:
    """[GET /api/v1/permissions/roles] 角色列表（含权限码+用户数）。需 user:read。"""
    stmt = select(Role).options(selectinload(Role.permissions))
    roles = (await db.execute(stmt)).unique().scalars().all()

    # 一次查询获取所有角色用户数
    counts: dict[Any, int] = {
        r[0]: r[1] for r in (await db.execute(
            select(UserRole.role_id, func.count(UserRole.user_id))
            .where(UserRole.role_id.in_([r.id for r in roles]))
            .group_by(UserRole.role_id)
        )).all()
    }

    return [{"id": str(r.id), "code": r.code or "", "name": r.name,
             "description": r.description or "", "user_count": counts.get(r.id, 0),
             "permissions": sorted(p.code for p in (r.permissions or []) if p)}
            for r in roles]


@router.get("")
async def permissions_matrix(db: AsyncSession = Depends(get_db),
                             _user: User = _PERM_READ) -> dict[str, Any]:
    """[GET /api/v1/permissions] 权限矩阵（角色×权限）。需 user:read。"""
    perms = (await db.execute(select(Permission).order_by(Permission.code))).scalars().all()
    roles = (await db.execute(
        select(Role).options(selectinload(Role.permissions))
    )).unique().scalars().all()

    perm_codes = [p.code for p in perms]
    matrix = {
        r.name: {
            c: c in {p.code for p in (r.permissions or []) if p}
            for c in perm_codes
        }
        for r in roles
    }
    return {
        "permissions": [
            {"code": p.code, "serial": p.serial or "", "description": p.description or ""}
            for p in perms
        ],
        "roles": [r.name for r in roles], "matrix": matrix,
        "total_roles": len(roles), "total_permissions": len(perms),
    }


@router.get("/summary")
async def permissions_summary(db: AsyncSession = Depends(get_db),
                              _user: User = _PERM_READ) -> dict[str, Any]:
    """[GET /api/v1/permissions/summary] 角色/权限/用户统计。需 user:read。"""
    return {"total_roles": (await db.execute(select(func.count(Role.id)))).scalar() or 0,
            "total_permissions": (
                await db.execute(select(func.count(Permission.id)))
            ).scalar() or 0,
            "total_users_with_roles": (
                await db.execute(select(func.count(func.distinct(UserRole.user_id))))
            ).scalar() or 0,
            "admin_count": (await db.execute(
                select(func.count(UserRole.user_id)).where(
                    UserRole.role_id.in_(select(Role.id).where(Role.name == "admin")))
            )).scalar() or 0}


# ── 角色 CRUD ──────────────────────────────────────────

def _check_admin(r: Any) -> None:
    """校验角色存在且非 admin —— 不存在抛 404，是 admin 抛 400。"""
    if not r:
        raise HTTPException(status_code=404, detail="角色不存在")
    if r.name.lower() == "admin":
        raise HTTPException(status_code=400, detail="admin 角色不可编辑或删除")


_PERM_CODE_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*:[a-zA-Z0-9_-]{1,63}$")


async def _get_role(db: AsyncSession, role_id: str) -> Role:
    """按 ID 查询角色，非法 ID 或不存在均抛 404。"""
    try:
        rid = UUID(role_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="角色不存在") from None
    r = await db.get(Role, rid)
    if not r:
        raise HTTPException(status_code=404, detail="角色不存在")
    return r


async def _menu_id_for_code(db: AsyncSession, code: str) -> UUID | None:
    """menu:{code} 动态权限 → 对应菜单 id；匹配不到（如 menu:write）返回 None。"""
    if not code.startswith("menu:"):
        return None
    row = await db.execute(select(Menu.id).where(Menu.code == code[5:]))
    return row.scalar_one_or_none()


async def _sync_permissions(db: AsyncSession, role: Any, perm_codes: Any) -> None:
    """同步角色权限：清旧→补缺→关联。权限码限 resource:action（≤64，禁通配符）。"""
    for code in perm_codes:
        if not (isinstance(code, str) and len(code) <= 64
                and _PERM_CODE_RE.fullmatch(code)):
            raise HTTPException(
                status_code=400,
                detail="权限码不合法：需 resource:action，≤64 字符，禁通配符",
            )
    await db.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
    for code in perm_codes:
        p = (await db.execute(
            select(Permission).where(Permission.code == code)
        )).scalar_one_or_none()
        if not p:
            p = Permission(code=code, description="", serial=generate_biz_code("PER"),
                           menu_id=await _menu_id_for_code(db, code))
            db.add(p)
            await db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=p.id))
    await db.flush()


@router.post("/roles", status_code=201)
async def create_role(data: CreateRoleRequest, db: AsyncSession = Depends(get_db),
                      _user: User = _PERM_WRITE) -> dict[str, Any]:
    """[POST /api/v1/permissions/roles] 创建角色。需 user:write；禁创建 admin。"""
    if data.name.lower() == "admin":
        raise HTTPException(status_code=400, detail="不能创建 admin 角色")
    if (await db.execute(select(Role).where(Role.name == data.name))).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="角色名已存在")

    r = Role(name=data.name, description=data.description, code=generate_biz_code("ROL"))
    db.add(r)
    await db.flush()
    await _sync_permissions(db, r, data.permissions)
    await refresh_permissions(db)
    return {"id": str(r.id), "code": r.code or "", "name": r.name,
            "description": r.description or "", "permissions": data.permissions}


@router.put("/roles/{role_id}")
async def update_role(role_id: str, data: CreateRoleRequest, db: AsyncSession = Depends(get_db),
                      _user: User = _PERM_WRITE) -> dict[str, Any]:
    """[PUT /api/v1/permissions/roles/{id}] 编辑角色。禁止改名为 admin。"""
    r = await _get_role(db, role_id)
    _check_admin(r)
    if data.name.lower() == "admin":
        raise HTTPException(status_code=400, detail="不能将角色改名为 admin")

    if data.name and data.name != r.name:
        r.name = data.name
    if data.description is not None:
        r.description = data.description
    if data.permissions is not None:
        await _sync_permissions(db, r, data.permissions)

    await db.flush()
    await refresh_permissions(db)
    return {"id": str(r.id), "code": r.code or "", "name": r.name,
            "description": r.description or "", "permissions": data.permissions or []}


@router.put("/roles/{role_id}/permissions")
async def update_role_permissions(
    role_id: str, body: dict[str, Any], db: AsyncSession = Depends(get_db),
    _user: User = _PERM_WRITE,
) -> dict[str, Any]:
    """[PUT /api/v1/permissions/roles/{id}/permissions] 分配角色权限。需 user:write。"""
    r = await _get_role(db, role_id)
    _check_admin(r)

    perm_codes = body.get("permissions", [])
    if not isinstance(perm_codes, list):
        raise HTTPException(status_code=400, detail="permissions 必须是数组")

    await _sync_permissions(db, r, perm_codes)
    await refresh_permissions(db)

    result = (await db.execute(
        select(Role).options(selectinload(Role.permissions)).where(Role.id == r.id)
    )).scalar_one()
    return {"id": str(result.id), "code": result.code or "", "name": result.name,
            "permissions": sorted(p.code for p in (result.permissions or []) if p),
            "cache_refreshed": True}


@router.delete("/roles/{role_id}")
async def delete_role(role_id: str, db: AsyncSession = Depends(get_db),
                      _user: User = _PERM_WRITE) -> dict[str, Any]:
    """[DELETE /api/v1/permissions/roles/{id}] 删除角色。需 user:write。"""
    r = await _get_role(db, role_id)
    _check_admin(r)

    await db.delete(r)
    await db.flush()
    await refresh_permissions(db)
    return {"deleted": True, "id": role_id}


# ── 缓存 ───────────────────────────────────────────────

@router.get("/cache")
async def cache_status(_user: User = _PERM_READ) -> dict[str, Any]:
    """[GET /permissions/cache] 角色快照状态（仅信息展示，裁决走 deps）。需 user:read。"""
    return {"roles_loaded": len(_cache.role_names), "stale_ms": round(_cache.stale_ms, 1),
            "role_names": sorted(_cache.role_names)}


@router.post("/refresh")
async def refresh_cache(db: AsyncSession = Depends(get_db),
                        _user: User = _PERM_WRITE) -> dict[str, Any]:
    """[POST /api/v1/permissions/refresh] 热加载权限缓存。需 user:write。"""
    await refresh_permissions(db)
    return {"status": "ok", "roles_loaded": len(_cache.role_names),
            "role_names": sorted(_cache.role_names)}


# ── 审计日志 ───────────────────────────────────────────

@router.get("/logs")
async def permission_logs(db: AsyncSession = Depends(get_db),
                          _user: User = _PERM_READ) -> list[dict[str, Any]]:
    """[GET /api/v1/permissions/logs] 最近 10 条审计日志。需 user:read。"""
    rows = (await db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(10)
    )).scalars().all()
    labels = {
        "create": "创建", "update": "修改", "delete": "删除",
        "login": "登录", "api_call": "调用",
    }
    return [{"id": str(r.id), "time": r.created_at.strftime("%H:%M") if r.created_at else "",
             "action": r.action or "", "action_label": labels.get(r.action or "", r.action or ""),
             "detail": r.detail or "", "user_id": str(r.user_id)[:8] if r.user_id else "系统"}
            for r in rows]
