"""统一裁决（决策层收敛）unit 矩阵 —— capability 能力码驱动。

get_current_user 已把运行时推导的能力码集写入 request.state.capability
（JWT=角色码 / api_key=owner∩声明 / agent_sa=声明集），本文件直接注入该
快照验证三种依赖的匹配语义（真实运行时不经过 scopes 字面兜底）：
- require_scope：JWT 短路；非 JWT 按 capability 精确 / resource:* / 超级匹配
- require_permission：JWT 也按 capability 裁决（admin 角色码 = ["*:*"] 短路）
- require_internal_permission：仅站内 JWT，外部一律 403（capability 再大也拦）

场景中的 capability 值对应真实推导（如 ["*:*"] = owner admin 的 key 代理
或 "*" 声明的 SA；["chat:*"] = 声明 resource:* 的 api_key）。
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from src.api.deps import (
    require_internal_permission,
    require_permission,
    require_scope,
)


class _User:
    """占位用户 —— 裁决只透传不读字段（capability 已注入 state）。"""

    def __init__(self, *, roles: list | None = None) -> None:
        self.id = uuid.uuid4()
        self.is_active = True
        self.roles = roles or []


def _req(auth_method: str, capability: list[str]) -> SimpleNamespace:
    """带认证状态与运行时 capability 快照的伪 Request。"""
    return SimpleNamespace(state=SimpleNamespace(
        auth_method=auth_method, capability=capability
    ))


async def _call(dep, method: str, capability: list[str], user: _User | None = None) -> None:
    """直调依赖：放行返回；403 抛 HTTPException。"""
    await dep(_req(method, capability), user or _User())


async def _denies(dep, method: str, capability: list[str]) -> HTTPException:
    with pytest.raises(HTTPException) as ei:
        await _call(dep, method, capability)
    return ei.value


# ── require_scope：JWT 短路（访问权由登录身份决定）────────────────────

async def test_jwt_short_circuits_even_with_empty_capability():
    """站内 JWT：capability 为空也放行（require_scope 不查 JWT 角色码）。"""
    await _call(require_scope("chat", "write"), "jwt", [])


# ── require_scope：非 JWT 按 capability 匹配 ──────────────────────

async def test_exact_capability_allows():
    """api_key capability 含 chat:write：放行。"""
    await _call(require_scope("chat", "write"), "api_key", ["chat:write"])


async def test_super_wildcard_allows():
    """owner admin 的 key 代理（capability ["*:*"]）：放行任意资源。"""
    await _call(require_scope("chat", "write"), "api_key", ["*:*"])


async def test_star_scope_allows():
    """能力含 "*"：放行（声明 "*" 的 SA/admin key 展开场景）。"""
    await _call(require_scope("chat", "write"), "agent_sa", ["*"])


async def test_resource_wildcard_action_allows():
    """resource:* 语法生效（scope 声明 agent:*）：同资源任意 action 放行。"""
    await _call(require_scope("agent", "write"), "api_key", ["agent:*"])


async def test_capability_mismatch_403():
    """capability 只含 chat:read：chat:write 收口 403。"""
    exc = await _denies(require_scope("chat", "write"), "api_key", ["chat:read"])
    assert exc.status_code == 403 and "chat:write" in exc.detail


# ── require_permission：JWT 也按 capability（admin 短路）────────────

async def test_jwt_role_codes_required():
    """JWT 角色码含 document:read：require_permission 放行。"""
    await _call(require_permission("document", "read"), "jwt", ["document:read"])


async def test_jwt_admin_short_circuit():
    """JWT admin 角色（capability ["*:*"]）：放行任意权限要求。"""
    await _call(require_permission("user", "manage"), "jwt", ["*:*"])


async def test_jwt_role_code_missing_403():
    """JWT 角色码不含 document:write：写面 403（不再 scope 短路）。"""
    exc = await _denies(require_permission("document", "write"), "jwt", ["document:read"])
    assert exc.status_code == 403 and "document:write" in exc.detail


async def test_external_matches_capability():
    """api_key（owner∩声明后 capability 含 code）：放行。"""
    await _call(require_permission("document", "read"), "api_key", ["document:read"])


# ── require_internal_permission：documents CRUD 读面仅站内 ──────────

async def test_internal_jwt_allowed():
    """站内 JWT 角色码含 document:read：文档读放行。"""
    await _call(require_internal_permission("document", "read"), "jwt", ["document:read"])


async def test_internal_jwt_admin_allowed():
    """站内 admin（["*:*"]）：放行。"""
    await _call(require_internal_permission("document", "read"), "jwt", ["*:*"])


@pytest.mark.parametrize("method,capability", [
    ("api_key", ["document:read"]),   # capability 覆盖也拦 —— gate 优先于能力
    ("api_key", ["*:*"]),             # 超级 key 也拦
    ("agent_sa", ["document:read"]),
    ("agent_sa", ["*:*"]),
])
async def test_internal_denies_external(method: str, capability: list[str]):
    """外部主体（API Key / SA）一律 403 —— 文档原文唯一出口 = 检索面。"""
    exc = await _denies(require_internal_permission("document", "read"), method, capability)
    assert exc.status_code == 403
    assert "检索面" in exc.detail
