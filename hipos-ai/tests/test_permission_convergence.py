"""权限收敛端点级证据 —— ASGITransport + 共享 hipos_test PG 库。

统一裁决（decision layer）下 SA / api_key 能力与 owner 角色的解耦实证：
(1) SA owner 角色加码后 SA capability 不变（声明集冻结，不随 owner 扩缩）
(2) api_key scope="*" 仍随 owner 实时扩权（owner 加码 key 自动扩权）
(3) resource:* scope 语法生效（agent:* 覆盖 agent:write）
(4) documents CRUD 读面仅站内：外部（key/SA 含 document:read / * 亦）一律 403，
    JWT（admin / 持 document:read 角色）正常 —— 文档唯一出口 = RAG 检索面
(5) 连接器工具按 capability 过滤：非 admin 主体持 connector:read 即见
    list_connector_actions / call_connector_action

放行面 monkeypatch agent_api.resolve_default_model 抛 599 stub：抵达 handler
即 599（非依赖层 403），避免真调 LLM/网关。
"""

import hashlib
import os
import uuid
from uuid import uuid4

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

# 角色 → 权限码映射（空 = 不挂码；admin 靠名字短路）
ROLE_PERMS = {
    "basic": ["conversation:read", "chat:read"],
    "doc-reader": ["document:read"],
    "agent-user": ["agent:write"],
    "connector": ["connector:read"],
    "admin": [],
}
# SA 窄声明：无 agent:write（测不随 owner 扩权）
NARROW_SA_SCOPES = "conversation:read,chat:read"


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
    role = Role(name=name, description=f"{name} 角色", code=f"ROL-EC5-{name}")
    db.add(role)
    await db.flush()
    for code in perm_codes:
        perm = (await db.execute(
            select(Permission).where(Permission.code == code)
        )).scalar_one_or_none()
        if not perm:
            perm = Permission(code=code, description=code, serial=f"PER-EC5-{code}")
            db.add(perm)
            await db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    return role


async def _mk_user(db: AsyncSession, name: str, role: Role) -> User:
    """建用户并关联角色。"""
    user = User(username=name, email=f"{name}@hipos.ai",
                hashed_password=hash_password("Hipos123!"), code=f"USR-EC5-{name}")
    db.add(user)
    await db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id))
    return user


@pytest_asyncio.fixture(scope="session")
async def seeded(_engine):
    """角色/用户集 + esc 的 key("*")/SA(窄)，doc 的 key/SA(document:read)。

    esc 初始 basic（无 agent:write）：key "*" 代理与 SA 声明均不含 agent → run 403；
    提权 admin 后 key 扩权（(2)）而 SA 冻结（(1)）。doc/star/conn/admin 为独立主体。
    """
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    key_es = "hipos-ec5-es-key-1234567890"
    sa_es = "hipos-ec5-es-sa-123456789000"
    key_doc = "hipos-ec5-doc-key-123456789"
    sa_doc = "hipos-ec5-doc-sa-12345678900"
    key_star = "hipos-ec5-star-key-123456789"
    async with maker() as db:
        roles: dict[str, Role] = {}
        for name, perms in ROLE_PERMS.items():
            roles[name] = await _mk_role(db, name, perms)
        esc = await _mk_user(db, "esc-owner", roles["basic"])
        doc = await _mk_user(db, "doc-owner", roles["doc-reader"])
        star = await _mk_user(db, "star-owner", roles["agent-user"])
        conn = await _mk_user(db, "conn-user", roles["connector"])
        admin = await _mk_user(db, "ec5-admin", roles["admin"])
        db.add_all([
            ApiKey(user_id=esc.id, name="esc-wide",
                   key_hash=_sha(key_es), key_prefix=key_es[:15], scopes="*"),
            AgentServiceAccount(owner_id=esc.id, name="esc-narrow",
                                api_key_hash=_sha(sa_es), key_prefix=sa_es[:15],
                                scopes=NARROW_SA_SCOPES, is_active=True),
            ApiKey(user_id=doc.id, name="doc-key",
                   key_hash=_sha(key_doc), key_prefix=key_doc[:15], scopes="document:read"),
            AgentServiceAccount(owner_id=doc.id, name="doc-sa",
                                api_key_hash=_sha(sa_doc), key_prefix=sa_doc[:15],
                                scopes="document:read", is_active=True),
            ApiKey(user_id=star.id, name="star-key",
                   key_hash=_sha(key_star), key_prefix=key_star[:15], scopes="agent:*"),
        ])
        await db.commit()
    return {"esc_id": str(esc.id), "admin_id": str(admin.id),
            "doc_id": str(doc.id), "conn_id": str(conn.id),
            "key_es": key_es, "sa_es": sa_es,
            "key_doc": key_doc, "sa_doc": sa_doc, "key_star": key_star}


@pytest_asyncio.fixture(scope="module")
async def client(_engine, seeded):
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


def _jwt(seeded: dict, user_id: str, roles: list[str]) -> str:
    """站内 JWT（roles 仅入 token，实际能力由 DB 角色裁决）。"""
    return create_token(user_id, roles)


async def _agent_run(client: AsyncClient, raw: str):
    """raw 凭证调 POST /agent/run。"""
    return await client.post("/api/v1/agent/run",
                             headers={"Authorization": f"Bearer {raw}"},
                             json={"input": "hello"})


async def _grant_admin(_engine, user_id: str) -> None:
    """给用户挂 admin 角色（模拟站内提权，独立 session 持久化）。"""
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        admin_role = (await db.execute(
            select(Role).where(Role.name == "admin")
        )).scalar_one()
        user = await db.get(User, uuid.UUID(user_id))
        db.add(UserRole(user_id=user.id, role_id=admin_role.id))
        await db.commit()


# ── (1)(2) SA 冻结 vs key "*" 实时代理 ──────────────────────────

async def test_owner_upgrade_extends_key_not_sa(client, seeded, monkeypatch, _engine):
    """owner 提权 admin：key "*" 随即扩权放行；SA 声明集冻结仍 403。"""

    async def _stub_model(db):
        raise HTTPException(status_code=599, detail="stub-model")

    monkeypatch.setattr(agent_api, "resolve_default_model", _stub_model)

    # 提权前：owner basic 无 agent:write → key 代理与 SA 声明都不含 → 均 403
    assert (await _agent_run(client, seeded["key_es"])).status_code == 403
    assert (await _agent_run(client, seeded["sa_es"])).status_code == 403

    await _grant_admin(_engine, seeded["esc_id"])

    # (2) api_key "*" = owner 实时代理：owner 变 admin → capability ["*:*"] → 放行 599
    r = await _agent_run(client, seeded["key_es"])
    assert r.status_code == 599
    # (1) SA = 自身声明集：owner 已 admin，窄声明仍无 agent:write → 冻结 403
    assert (await _agent_run(client, seeded["sa_es"])).status_code == 403


# ── (3) resource:* scope 语法 ──────────────────────────────────

async def test_resource_wildcard_scope_grammar(client, seeded, monkeypatch):
    """key 声明 agent:*（owner 持 agent:write）→ capability 含码 → agent/run 放行。"""

    async def _stub_model(db):
        raise HTTPException(status_code=599, detail="stub-model")

    monkeypatch.setattr(agent_api, "resolve_default_model", _stub_model)
    r = await _agent_run(client, seeded["key_star"])
    assert r.status_code == 599


# ── (4) documents CRUD 读面 internal-only ──────────────────────

def _doc_read_paths() -> list[str]:
    """5 个读端点；带 id 用随机（过闸后 404 区分 gate）。"""
    doc_id = str(uuid4())
    return ["", "/stats", f"/{doc_id}", f"/{doc_id}/chunks", f"/{doc_id}/download"]


async def test_documents_reads_external_403_even_with_capability(client, seeded):
    """key/SA（声明含 document:read 且 owner 支持）对 5 个读端点一律 403。

    证明 internal gate 先于 capability：对外文档数据唯一出口 = 检索面。
    """
    for path in _doc_read_paths():
        assert (await client.get(
            f"/api/v1/documents{path}",
            headers={"Authorization": f"Bearer {seeded['key_doc']}"},
        )).status_code == 403, f"key 应被拦: {path}"
        assert (await client.get(
            f"/api/v1/documents{path}",
            headers={"Authorization": f"Bearer {seeded['sa_doc']}"},
        )).status_code == 403, f"SA 应被拦: {path}"


async def test_documents_reads_jwt_still_full(client, seeded):
    """JWT 站内语义全保留：admin 过闸（列表 200 / id 404 非 403）；doc 角色 200。"""
    admin = {"Authorization": f"Bearer {_jwt(seeded, seeded['admin_id'], ['admin'])}"}
    assert (await client.get("/api/v1/documents", headers=admin)).status_code == 200
    assert (await client.get("/api/v1/documents/stats", headers=admin)).status_code == 200
    ghost = str(uuid4())
    for path in (f"/{ghost}", f"/{ghost}/chunks", f"/{ghost}/download"):
        r = await client.get(f"/api/v1/documents{path}", headers=admin)
        assert r.status_code == 404, f"admin 过闸后应为 404: {path}"
    doc = {"Authorization": f"Bearer {_jwt(seeded, seeded['doc_id'], ['doc-reader'])}"}
    assert (await client.get("/api/v1/documents", headers=doc)).status_code == 200


# ── (6) 默认 user 角色委托面（seed 生产载体）─────────────────────

def test_seed_user_role_carries_chat_agent_codes():
    """seed 默认 user 角色须含 chat/agent 码。

    capability 模型下 owner 角色码 = 委托上限：普通 user 的 "*" key / SA 靠它
    才能代理 chat·agent。chat/agent 端点走 require_scope JWT 短路（UI 人人可用），
    补码纯放委托面、不放大 JWT —— 撤码会使普通用户 key 静默丢聊天，属回归。
    """
    from src.seed import ROLES

    user_codes = {code for code, _desc in ROLES["user"]}
    assert {"chat:read", "chat:write", "agent:write"} <= user_codes

async def test_connector_tools_visible_for_capability_non_admin(client, seeded):
    """持 connector:read 的非 admin 主体：连接器动作工具 available=True。"""
    r = await client.get(
        "/api/v1/agent/tools",
        headers={"Authorization": f"Bearer {_jwt(seeded, seeded['conn_id'], ['connector'])}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["authenticated"] is True
    tools = {t["name"]: t["available"] for t in body["tools"]}
    assert tools["list_connector_actions"] is True
    assert tools["call_connector_action"] is True
