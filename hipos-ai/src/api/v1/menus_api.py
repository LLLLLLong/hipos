"""菜单管理 API —— 侧边栏菜单 CRUD + 批量排序 + 菜单权限联动。

GET    /api/v1/menus          → 菜单列表（扁平按 DFS 全序返回，含 parent 层级）
POST   /api/v1/menus          → 创建菜单（code 冲突 409；父缺失 404；非法父 400）
PUT    /api/v1/menus/{code}   → 更新菜单（code 变更联动重命名 menu:{code} 权限）
DELETE /api/v1/menus/{code}   → 删除菜单（有子菜单 400 拦截；级联清理可见性权限）
POST   /api/v1/menus/reorder  → 批量排序（同层兄弟语义，按传入 DFS 全序赋 index）

层级：parent_id="0"（哨兵）=顶级，否则为父 id uuid 串；parent_ids 为祖先链。
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_optional_user, require_permission
from src.core.codegen import generate_biz_code
from src.core.permission_cache import refresh_permissions
from src.infra.database import get_db
from src.models.menu import Menu
from src.models.rbac import Permission, RolePermission
from src.models.user import User
from src.schemas.menu import MenuCreate, MenuReorder, MenuUpdate
from src.services.menu_service import (
    MenuHierarchyError,
    MenuParentNotFoundError,
    fetch_all,
    has_children,
    refresh_descendants,
    validate_parent,
)

router = APIRouter(prefix="/menus", tags=["menus"])
_AUTH = Depends(get_optional_user)
_WRITE = Depends(require_permission("menu", "write"))
_TOP = "0"


def _gen_serial() -> str:
    return generate_biz_code("MEN")


def _to_http(exc: MenuHierarchyError) -> HTTPException:
    status = 404 if isinstance(exc, MenuParentNotFoundError) else 400
    return HTTPException(status_code=status, detail=str(exc))


async def _get_menu(db: AsyncSession, code: str) -> Menu | None:
    """按 code 查询菜单项。"""
    result = await db.execute(select(Menu).where(Menu.code == code))
    return result.scalar_one_or_none()


def _normalize_parent(parent_id: str | None) -> str:
    return (parent_id or _TOP).strip() or _TOP


async def _rename_menu_permission(db: AsyncSession, old_code: str,
                                  new_code: str, menu_id: uuid.UUID) -> bool:
    """菜单 code 变更联动：menu:{旧code} → menu:{新code} 并补设 menu_id。

    目标 code 权限已存在（冲突）时跳过且返回 False（不覆盖他人权限），
    调用方据此回滚菜单 code，保证菜单与权限不脱节。
    """
    conflict = await db.execute(
        select(Permission.id).where(Permission.code == f"menu:{new_code}")
    )
    if conflict.scalar_one_or_none():
        return False
    p = (await db.execute(
        select(Permission).where(Permission.code == f"menu:{old_code}")
    )).scalar_one_or_none()
    if p:
        p.code = f"menu:{new_code}"
        p.menu_id = menu_id
        await db.flush()
    return True


async def _delete_menu_permission(db: AsyncSession, code: str, menu_id: uuid.UUID) -> None:
    stmt = select(Permission).where(
        (Permission.code == f"menu:{code}") | (Permission.menu_id == menu_id)
    )
    for p in (await db.execute(stmt)).scalars().all():
        await db.execute(
            delete(RolePermission).where(RolePermission.permission_id == p.id)
        )
        await db.delete(p)
        await db.flush()


def _to_api(m: Menu) -> dict[str, Any]:
    return {"id": str(m.id), "serial": m.serial, "code": m.code, "name": m.name,
            "path": m.path, "icon": m.icon or "", "parent_id": m.parent_id,
            "parent_ids": m.parent_ids, "sort_order": m.sort_order,
            "is_active": m.is_active}


@router.get("")
async def list_menus(
    db: AsyncSession = Depends(get_db), _user: User | None = _AUTH,
) -> list[dict[str, Any]]:
    """[GET /api/v1/menus] 菜单列表（按 DFS 全序），前端据此组树。"""
    result = await db.execute(
        select(Menu).order_by(Menu.sort_order.asc(), Menu.id.asc())
    )
    return [_to_api(m) for m in result.scalars().all()]


@router.post("", status_code=201)
async def create_menu(data: MenuCreate, db: AsyncSession = Depends(get_db),
                      _user: User = _WRITE) -> dict[str, Any]:
    """[POST /api/v1/menus] 创建菜单：code 冲突 409；父缺失 404；非法父 400。"""
    if await _get_menu(db, data.code):
        raise HTTPException(status_code=409, detail=f"菜单 code '{data.code}' 已存在")
    parent_id = _normalize_parent(data.parent_id)
    try:
        parent_ids = validate_parent(parent_id, None, await fetch_all(db))
    except MenuHierarchyError as exc:
        raise _to_http(exc) from exc
    payload = data.model_dump(exclude={"parent_id"})
    item = Menu(**payload, serial=_gen_serial(), parent_id=parent_id,
                parent_ids=parent_ids)
    db.add(item)
    await db.flush()
    return _to_api(item)


@router.put("/{code}")
async def update_menu(code: str, data: MenuUpdate,
                      db: AsyncSession = Depends(get_db), _user: User = _WRITE) -> dict[str, Any]:
    """[PUT /api/v1/menus/{code}] 更新菜单；父级变更先做防环校验并级联刷子树。

    code 变更联动重命名可见性权限；目标 code 权限已存在则回滚菜单 code。
    """
    item = await _get_menu(db, code)
    if not item:
        raise HTTPException(status_code=404, detail="菜单不存在")
    if data.code and data.code != code and await _get_menu(db, data.code):
        raise HTTPException(status_code=409, detail=f"菜单 code '{data.code}' 已存在")
    updates = data.model_dump(exclude_none=True)
    new_parent = updates.pop("parent_id", None)
    if new_parent is not None:
        parent_id = _normalize_parent(new_parent)
        rows = await fetch_all(db)
        try:
            parent_ids = validate_parent(parent_id, item, rows)
        except MenuHierarchyError as exc:
            raise _to_http(exc) from exc
        item.parent_id = parent_id
        item.parent_ids = parent_ids
        refresh_descendants(rows, item)
    for key, value in updates.items():
        if hasattr(item, key):
            setattr(item, key, value)
    await db.flush()
    if item.code != code:
        if not await _rename_menu_permission(db, code, item.code, item.id):
            item.code = code
            await db.flush()
        await refresh_permissions(db)
    return _to_api(item)


@router.delete("/{code}")
async def delete_menu(code: str, db: AsyncSession = Depends(get_db),
                      _user: User = _WRITE) -> dict[str, Any]:
    """[DELETE /api/v1/menus/{code}] 删除菜单；有子菜单 400 拦截，级联清理权限。"""
    item = await _get_menu(db, code)
    if not item:
        raise HTTPException(status_code=404, detail="菜单不存在")
    if has_children(await fetch_all(db), item):
        raise HTTPException(status_code=400, detail="该菜单存在子菜单，请先删除或迁移其子菜单")
    # 先删挂 menu_id 的可见性权限，再删菜单 —— FK 开启后 Permission.menu_id
    # 为 RESTRICT，顺序颠倒会报约束错误
    await _delete_menu_permission(db, code, item.id)
    await db.delete(item)
    await db.flush()
    await refresh_permissions(db)
    return {"detail": "ok"}


@router.post("/reorder")
async def reorder_menus(
    data: MenuReorder,
    db: AsyncSession = Depends(get_db), _user: User = _WRITE,
) -> list[dict[str, Any]]:
    """[POST /api/v1/menus/reorder] 按传入 DFS 全序重写同层兄弟排序。"""
    for index, code in enumerate(data.codes, start=1):
        item = await _get_menu(db, code)
        if item and item.sort_order != index:
            item.sort_order = index
    await db.flush()
    result = await db.execute(
        select(Menu).order_by(Menu.sort_order.asc(), Menu.id.asc())
    )
    return [_to_api(m) for m in result.scalars().all()]
