"""菜单层级服务 —— 维护 parent/parent_ids 祖先链、环校验与子树级联刷新。

层级约定：parent_id="0"（哨兵）= 顶级，否则为父菜单 id 的 uuid 字符串；
parent_ids 为祖先链（含哨兵不含自身），如 "0" 或 "0,<父id>"。
本模块不依赖 FastAPI，通过领域异常表达错误，由 API 层映射为 HTTP 状态码。
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.menu import Menu

TOP_PARENT = "0"


class MenuHierarchyError(ValueError):
    """菜单层级非法（构成环、非法父 UUID 等）→ API 400。"""


class MenuParentNotFoundError(MenuHierarchyError):
    """候选父菜单不存在 → API 404。"""


async def fetch_all(db: AsyncSession) -> list[Menu]:
    """拉取全部菜单（量小，内存建树足够）。"""
    result = await db.execute(select(Menu))
    return list(result.scalars().all())


def _children_map(rows: list[Menu]) -> dict[str, list[Menu]]:
    """parent_id → 直接子菜单（每层按 sort_order 排）。"""
    buckets: dict[str, list[Menu]] = {}
    for m in rows:
        buckets.setdefault(m.parent_id, []).append(m)
    for children in buckets.values():
        children.sort(key=lambda c: (c.sort_order, c.code))
    return buckets


def _descendant_ids(rows: list[Menu], root_id: uuid.UUID) -> set[str]:
    """收集 root_id 之下全部子孙 id（不含 root），用于环校验。"""
    children = _children_map(rows)
    out: set[str] = set()
    stack = [root_id]
    while stack:
        current = stack.pop()
        for child in children.get(str(current), ()):
            if str(child.id) not in out:
                out.add(str(child.id))
                stack.append(child.id)
    return out


def validate_parent(parent_id: str, moving: Menu | None, rows: list[Menu]) -> str:
    """校验候选父并返回该节点应写入的 parent_ids。

    - "0" 或空 → 顶级（返回 "0"）
    - 候选父 id 非合法 UUID / 候选父是自身或其子孙 → MenuHierarchyError（400）
    - 候选父不存在 → MenuParentNotFoundError（404）
    """
    pid = (parent_id or TOP_PARENT).strip()
    if pid == TOP_PARENT:
        return TOP_PARENT
    try:
        uuid.UUID(pid)
    except ValueError as exc:
        raise MenuHierarchyError(f"上级菜单 id '{pid}' 不是合法 UUID") from exc
    parent = next((m for m in rows if str(m.id) == pid), None)
    if parent is None:
        raise MenuParentNotFoundError("上级菜单不存在，请刷新后重试")
    if moving is not None and (
        pid == str(moving.id) or pid in _descendant_ids(rows, moving.id)
    ):
        raise MenuHierarchyError("上级菜单不能是自身或其子孙菜单")
    return f"{parent.parent_ids},{parent.id}"


def has_children(rows: list[Menu], node: Menu) -> bool:
    """node 是否存在直接子菜单（有子菜单时禁止删除）。"""
    return any(m.parent_id == str(node.id) for m in rows)


def refresh_descendants(rows: list[Menu], node: Menu) -> None:
    """node 父级变更后，按其新祖先链前缀级联刷新整棵子树的 parent_ids。

    子.parent_ids = 父.parent_ids + "," + 父.id，DFS 递归逐层推进。
    """
    children = _children_map(rows)

    def walk(parent: Menu) -> None:
        prefix = f"{parent.parent_ids},{parent.id}"
        for child in children.get(str(parent.id), ()):
            child.parent_ids = prefix
            walk(child)

    walk(node)
