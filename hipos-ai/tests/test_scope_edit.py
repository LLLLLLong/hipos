"""scope 可编辑端点级证据 —— PATCH scope 即时生效 + SA 默认契约 create。

覆盖：
- API Key PATCH /api-keys/{id}/scopes：owner 更新、缩窄后同 raw 凭证即时 403、
  非 owner 403 / 不存在 404 / 未登录 401 / 非法格式 400。
- Agent SA PATCH /service-accounts/{id}/scopes：收窄→403、放回→恢复（闭环可逆）、
  越 owner 权限面 403、非 owner 404、非法格式 400。
- SA 默认契约 create 回归：owner 拥有 agent:write 权限时创建含 agent:write 的默认
  契约 SA 成功（覆盖 seed 缺 agent:write → 授权悬空的修复）；无 agent:write 的 owner 403。

放行面均 monkeypatch agent_api.resolve_default_model 抛 599 stub：请求若能抵达
handler 即返回 599（而非依赖层 403），避免真调 LLM/网关。
"""

import hashlib
import os
import uuid

# conftest 已注入；此处再防御一次，保证本文件单独运行时 JWT 可用
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.v1 import agent_api
from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.api_key import ApiKey
from src.models.rbac import Permission, Role, RolePermission, UserRole
from src.models.service_account import AgentServiceAccount
from src.models.user import User

# 与 schema/model/deps 同串归拢的 SA 默认契约
DEFAULT_SA_SCOPES = "conversation:read,chat:write,agent:write"
# 无 agent:write 的收窄 scope（测收窄即时生效 / 越界）
NARROW_SCOPES = "conversation:read,chat:read"
# owner full 角色权限：须覆盖 DEFAULT_SA_SCOPES 每一项才可创建/授予默认契约
FULL_PERMS = ["conversation:read", "chat:read", "chat:write", "agent:write"]
# limited 角色权限：无 agent:write
LIMITED_PERMS = ["conversation:read", "chat:read"]


def _sha(raw: str) -> str:
    """原始密钥 sha256，与认证链 key_hash 存储一致。"""
    return hashlib.sha256(raw.encode()).hexdigest()


@pytest_asyncio.fixture(scope="session")
async def _engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


async def _mk_role(db: AsyncSession, name: str, perm_codes: list[str]) -> Role:
    """建角色并挂指定权限码（测试库全新，无幂等需求）。"""
    role = Role(name=name, description=f"{name} 角色", code=f"ROL-TEST-{name}")
    db.add(role)
    await db.flush()
    for code in perm_codes:
        perm = (await db.execute(
            select(Permission).where(Permission.code == code)
        )).scalar_one_or_none()
        if not perm:
            perm = Permission(code=code, description=code, serial=f"PER-TEST-{code}")
            db.add(perm)
            await db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    return role


@pytest_asyncio.fixture(scope="session")
async def seeded(_engine):
    """owner（full 权限）+ limited（无 agent:write）+ 各自 key/SA。

    注意各行互不重叠：edit-key 供 PATCH 改写测试、wide-key 保持 "*" 供
    tighten 即时生效测试、full-sa/limited-sa 供 SA 面 —— 避免 session 级
    共享库内测试间的状态污染（改写行不被他行复用）。
    """
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    owner_id, limited_id = uuid.uuid4(), uuid.uuid4()
    edit_key = "hipos-test-scopeedit-edit-key-0001"
    wide_key = "hipos-test-scopeedit-wide-key-001"
    full_sa = "hipos-sa-scopeedit-full-000000001"
    limited_sa = "hipos-sa-scopeedit-limited-0000001"
    async with maker() as db:
        owner = User(username="scopeowner", email="scopeowner@hipos.ai",
                     hashed_password=hash_password("Hipos123!"), code="USR-SCOPE", id=owner_id)
        limited = User(username="scopelimited", email="scopelimited@hipos.ai",
                       hashed_password=hash_password("Hipos123!"), code="USR-SCOPEL",
                       id=limited_id)
        db.add_all([owner, limited])
        await db.flush()
        owner_role = await _mk_role(db, "full-owner", FULL_PERMS)
        limited_role = await _mk_role(db, "basic-user", LIMITED_PERMS)
        db.add_all([
            UserRole(user_id=owner.id, role_id=owner_role.id),
            UserRole(user_id=limited.id, role_id=limited_role.id),
        ])
        db.add_all([
            ApiKey(user_id=owner_id, name="edit-key",
                   key_hash=_sha(edit_key), key_prefix=edit_key[:15], scopes="chat:read"),
            ApiKey(user_id=owner_id, name="wide-key",
                   key_hash=_sha(wide_key), key_prefix=wide_key[:15], scopes="*"),
            AgentServiceAccount(owner_id=owner_id, name="full-sa",
                                api_key_hash=_sha(full_sa), key_prefix=full_sa[:15],
                                scopes=DEFAULT_SA_SCOPES, is_active=True),
            AgentServiceAccount(owner_id=limited_id, name="limited-sa",
                                api_key_hash=_sha(limited_sa), key_prefix=limited_sa[:15],
                                scopes=NARROW_SCOPES, is_active=True),
        ])
        await db.commit()
    return {"owner_id": str(owner_id), "limited_id": str(limited_id),
            "edit_key": edit_key, "wide_key": wide_key,
            "full_sa": full_sa, "limited_sa": limited_sa}


@pytest_asyncio.fixture(scope="session")
async def client(_engine):
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with maker() as db:
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.pop(get_db, None)


def _owner_jwt(seeded: dict) -> str:
    """owner 站内 JWT（PATCH 编辑走登录态管理面）。"""
    return create_token(seeded["owner_id"], ["full-owner"])


def _limited_jwt(seeded: dict) -> str:
    return create_token(seeded["limited_id"], ["basic-user"])


async def _list_key_id(client: AsyncClient, token: str, name: str) -> str:
    """GET /api-keys 中指定 name 的 id。"""
    r = await client.get("/api/v1/api-keys", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    return next(k["id"] for k in r.json() if k["name"] == name)


async def _list_sa_id(client: AsyncClient, token: str, name: str) -> str:
    """GET /service-accounts 中指定 name 的 id。"""
    r = await client.get("/api/v1/service-accounts",
                         headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    return next(a["id"] for a in r.json() if a["name"] == name)


async def _run_with(client: AsyncClient, raw: str):
    """raw 凭证（key/SA）调 POST /agent/run 返回响应对象。"""
    return await client.post(
        "/api/v1/agent/run",
        headers={"Authorization": f"Bearer {raw}"},
        json={"input": "hello"},
    )


# ── API Key PATCH scope ──

async def test_api_key_scopes_owner_updates(client, seeded):
    """owner PATCH 自己 key → 200 生效，GET 列表确认真实落库。"""
    key_id = await _list_key_id(client, _owner_jwt(seeded), "edit-key")
    r = await client.patch(
        f"/api/v1/api-keys/{key_id}/scopes",
        headers={"Authorization": f"Bearer {_owner_jwt(seeded)}"},
        json={"scopes": "chat:read,chat:write"},
    )
    assert r.status_code == 200
    assert r.json()["scopes"] == "chat:read,chat:write"

    again = await client.get(
        "/api/v1/api-keys", headers={"Authorization": f"Bearer {_owner_jwt(seeded)}"}
    )
    row = next(k for k in again.json() if k["id"] == key_id)
    assert row["scopes"] == "chat:read,chat:write"


async def test_api_key_scopes_tighten_blocks_immediately(client, seeded, monkeypatch):
    """宽 key 到 handler（599 stub）→ PATCH 收窄去 agent:write → 同 key 立即 403。"""

    async def _stub_model(db):
        raise HTTPException(status_code=599, detail="stub-model")

    monkeypatch.setattr(agent_api, "resolve_default_model", _stub_model)
    key_id = await _list_key_id(client, _owner_jwt(seeded), "wide-key")

    assert (await _run_with(client, seeded["wide_key"])).status_code == 599  # "*" 全放行

    r = await client.patch(
        f"/api/v1/api-keys/{key_id}/scopes",
        headers={"Authorization": f"Bearer {_owner_jwt(seeded)}"},
        json={"scopes": NARROW_SCOPES},  # 无 agent:write
    )
    assert r.status_code == 200

    after = await _run_with(client, seeded["wide_key"])
    assert after.status_code == 403
    assert "agent:write" in after.json()["detail"]


async def test_api_key_scopes_non_owner_403(client, seeded):
    key_id = await _list_key_id(client, _owner_jwt(seeded), "edit-key")
    r = await client.patch(
        f"/api/v1/api-keys/{key_id}/scopes",
        headers={"Authorization": f"Bearer {_limited_jwt(seeded)}"},
        json={"scopes": "chat:read"},
    )
    assert r.status_code == 403
    assert "无权操作" in r.json()["detail"]


async def test_api_key_scopes_missing_404_and_unauth_401(client, seeded):
    ghost = await client.patch(
        f"/api/v1/api-keys/{uuid.uuid4()}/scopes",
        headers={"Authorization": f"Bearer {_owner_jwt(seeded)}"},
        json={"scopes": "chat:read"},
    )
    assert ghost.status_code == 404

    key_id = await _list_key_id(client, _owner_jwt(seeded), "edit-key")
    anon = await client.patch(
        f"/api/v1/api-keys/{key_id}/scopes", json={"scopes": "chat:read"}
    )
    assert anon.status_code == 401


async def test_api_key_scopes_invalid_format_400(client, seeded):
    key_id = await _list_key_id(client, _owner_jwt(seeded), "edit-key")
    r = await client.patch(
        f"/api/v1/api-keys/{key_id}/scopes",
        headers={"Authorization": f"Bearer {_owner_jwt(seeded)}"},
        json={"scopes": "conversation"},  # 无 action 段
    )
    assert r.status_code == 400


# ── Agent SA PATCH scope ──

async def test_sa_scopes_narrow_then_restore_roundtrip(client, seeded, monkeypatch):
    """SA 默认契约（含 agent:write）放行 → PATCH 收窄 → 403 → PATCH 放回 → 恢复 599。"""

    async def _stub_model(db):
        raise HTTPException(status_code=599, detail="stub-model")

    monkeypatch.setattr(agent_api, "resolve_default_model", _stub_model)
    owner_jwt = _owner_jwt(seeded)
    sa_id = await _list_sa_id(client, owner_jwt, "full-sa")

    assert (await _run_with(client, seeded["full_sa"])).status_code == 599  # 含 agent:write

    narrow = await client.patch(
        f"/api/v1/service-accounts/{sa_id}/scopes",
        headers={"Authorization": f"Bearer {owner_jwt}"},
        json={"scopes": NARROW_SCOPES},
    )
    assert narrow.status_code == 200
    assert narrow.json()["scopes"] == NARROW_SCOPES

    blocked = await _run_with(client, seeded["full_sa"])
    assert blocked.status_code == 403
    assert "agent:write" in blocked.json()["detail"]

    restore = await client.patch(
        f"/api/v1/service-accounts/{sa_id}/scopes",
        headers={"Authorization": f"Bearer {owner_jwt}"},
        json={"scopes": DEFAULT_SA_SCOPES},
    )
    assert restore.status_code == 200

    assert (await _run_with(client, seeded["full_sa"])).status_code == 599  # 放回即恢复


async def test_sa_scopes_beyond_owner_403(client, seeded):
    """limited owner（无 agent:write）把自己 SA 扩到 agent:write → 越权 403。"""
    limited_jwt = _limited_jwt(seeded)
    sa_id = await _list_sa_id(client, limited_jwt, "limited-sa")
    r = await client.patch(
        f"/api/v1/service-accounts/{sa_id}/scopes",
        headers={"Authorization": f"Bearer {limited_jwt}"},
        json={"scopes": DEFAULT_SA_SCOPES},  # 含 agent:write，越 owner 权限面
    )
    assert r.status_code == 403
    assert "agent:write" in r.json()["detail"]


async def test_sa_scopes_non_owner_404(client, seeded):
    sa_id = await _list_sa_id(client, _owner_jwt(seeded), "full-sa")
    r = await client.patch(
        f"/api/v1/service-accounts/{sa_id}/scopes",
        headers={"Authorization": f"Bearer {_limited_jwt(seeded)}"},  # 非 owner
        json={"scopes": NARROW_SCOPES},
    )
    assert r.status_code == 404


async def test_sa_scopes_invalid_format_400(client, seeded):
    owner_jwt = _owner_jwt(seeded)
    sa_id = await _list_sa_id(client, owner_jwt, "full-sa")
    r = await client.patch(
        f"/api/v1/service-accounts/{sa_id}/scopes",
        headers={"Authorization": f"Bearer {owner_jwt}"},
        json={"scopes": "conversation"},  # 无 action 段 → validate_scopes 400
    )
    assert r.status_code == 400


# ── SA 默认契约 create（seed agent:write 授权悬空修复回归）──

async def test_create_sa_default_contract_succeeds(client, seeded):
    """owner 拥有 agent:write → 默认契约（含 agent:write）create 201。

    回归点：seed PERMISSIONS 曾缺 agent:write，owner perms 无此码时
    _resolve_scopes 会 403「权限超出所有者范围: agent:write」。
    """
    r = await client.post(
        "/api/v1/service-accounts",
        headers={"Authorization": f"Bearer {_owner_jwt(seeded)}"},
        json={"name": "default-contract-sa"},  # scopes 缺省 → schema 默认契约
    )
    assert r.status_code == 201
    assert r.json()["scopes"] == DEFAULT_SA_SCOPES
    assert r.json()["key"].startswith("hipos-sa-")


async def test_create_sa_agent_write_beyond_owner_403(client, seeded):
    """limited owner 无 agent:write → 显式要求默认契约（含 agent:write）→ 越权 403。"""
    r = await client.post(
        "/api/v1/service-accounts",
        headers={"Authorization": f"Bearer {_limited_jwt(seeded)}"},
        json={"name": "overreaching-sa", "scopes": DEFAULT_SA_SCOPES},
    )
    assert r.status_code == 403
    assert "agent:write" in r.json()["detail"]
