"""菜单层级核心逻辑单元测试 —— 不依赖运行服务，纯内存组树验证。

覆盖：父不存在 404 语义异常、自身/子孙设父被拒、有子删除被拒、级联刷新祖先链。
"""

import uuid

import pytest

from src.models.menu import Menu
from src.services.menu_service import (
    MenuHierarchyError,
    MenuParentNotFoundError,
    has_children,
    refresh_descendants,
    validate_parent,
)


def _row(uid: uuid.UUID, code: str, parent_id: str = "0", parent_ids: str = "0") -> Menu:
    """构造一个最小 Menu 行（显式 id，便于无 DB 断言层级公式）。"""
    return Menu(id=uid, serial=f"SER-{code}", code=code, name=code,
                path=f"/{code}", parent_id=parent_id, parent_ids=parent_ids)


def _tree_rows() -> tuple[list[Menu], dict[str, Menu]]:
    """P(top) → C → G 三层 + 另一个顶级 R。"""
    p = _row(uuid.uuid4(), "parent")
    c = _row(uuid.uuid4(), "child", str(p.id), f"0,{p.id}")
    g = _row(uuid.uuid4(), "grand", str(c.id), f"0,{p.id},{c.id}")
    r = _row(uuid.uuid4(), "root2")
    return [p, c, g, r], {"p": p, "c": c, "g": g, "r": r}


def test_validate_top_level():
    """"0" / 空串 → 顶级，parent_ids 解析为 "0"。"""
    rows, _ = _tree_rows()
    assert validate_parent("0", None, rows) == "0"
    assert validate_parent("", None, rows) == "0"


def test_validate_parent_formula():
    """合法父 → 返回 父.parent_ids + "," + 父.id。"""
    rows, nodes = _tree_rows()
    assert validate_parent(str(nodes["p"].id), None, rows) == f"0,{nodes['p'].id}"
    # 已有子级 C 挂到其父 P 下（原父）→ 得到同样前缀，幂等合法
    assert validate_parent(str(nodes["p"].id), nodes["c"], rows) == f"0,{nodes['p'].id}"


def test_validate_parent_not_found():
    """候选父不存在 → MenuParentNotFoundError（API 映射 404）。"""
    rows, _ = _tree_rows()
    with pytest.raises(MenuParentNotFoundError):
        validate_parent(str(uuid.uuid4()), None, rows)


def test_validate_parent_invalid_uuid():
    """非法 UUID 父 → MenuHierarchyError（API 映射 400）。"""
    rows, _ = _tree_rows()
    with pytest.raises(MenuHierarchyError):
        validate_parent("not-a-uuid", None, rows)


def test_validate_parent_reject_self():
    """把自己设成自己的父 → 拒绝。"""
    rows, nodes = _tree_rows()
    with pytest.raises(MenuHierarchyError):
        validate_parent(str(nodes["p"].id), nodes["p"], rows)


def test_validate_parent_reject_descendant():
    """把节点设成其任一子孙（直接子/孙）的父 → 拒绝。"""
    rows, nodes = _tree_rows()
    with pytest.raises(MenuHierarchyError):
        validate_parent(str(nodes["c"].id), nodes["p"], rows)
    with pytest.raises(MenuHierarchyError):
        validate_parent(str(nodes["g"].id), nodes["p"], rows)


def test_has_children_blocks_delete():
    """有直接子菜单的节点禁止删除；叶子可删。"""
    rows, nodes = _tree_rows()
    assert has_children(rows, nodes["p"]) is True
    assert has_children(rows, nodes["c"]) is True
    assert has_children(rows, nodes["g"]) is False
    assert has_children(rows, nodes["r"]) is False


def test_refresh_descendants_reparents_subtree():
    """把 P 从顶级移入 R 下后，C/G 的 parent_ids 沿新链级联刷新。"""
    rows, nodes = _tree_rows()
    p = nodes["p"]
    p.parent_id = str(nodes["r"].id)
    p.parent_ids = validate_parent(p.parent_id, p, rows)
    refresh_descendants(rows, p)
    assert p.parent_ids == f"0,{nodes['r'].id}"
    assert nodes["c"].parent_ids == f"0,{nodes['r'].id},{p.id}"
    assert nodes["g"].parent_ids == f"0,{nodes['r'].id},{p.id},{nodes['c'].id}"
    # R 之下其它（无）不受影响；顶级 R 仍为 "0"
    assert nodes["r"].parent_ids == "0"
