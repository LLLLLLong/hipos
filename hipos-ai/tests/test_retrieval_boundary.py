"""检索访问边界权限矩阵单测 —— ASGITransport + 共享 hipos_test PG 库。

覆盖（双层可见性模型）：
- collection_access CRUD + resolve_sources 白名单解析
- 站内 jwt 全量可见（回归现状）／ SA/API Key 仅见授权集合／ 未授权主体全库检索空
- 显式越权 collection_id → /search /query 403；管理端点 GET/PUT access
- knowledge_search 工具 + workflow knowledge 节点的主体注入通道

通过 app.dependency_overrides 将 get_db 指向共享 hipos_test PG 库；
get_rag 打桩捕获 sources 参数，断言检索边界（无需真实索引）。
"""

import hashlib
import os
from uuid import UUID, uuid4

# conftest 已注入；此处再防御一次，保证本文件单独运行时 JWT 可用
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

import src.agent.tools as tools
from src.agent.registry import registry
from src.agent.tools import register_builtin_tools, retrieval_subject_var
from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.api_key import ApiKey
from src.models.collection import Collection
from src.models.collection_access import CollectionAccess
from src.models.document import Document
from src.models.rbac import Permission, Role, RolePermission, UserRole
from src.models.service_account import AgentServiceAccount
from src.models.user import User
from src.services.retrieval_boundary import (
    CollectionNotAuthorizedError,
    RetrievalSubject,
)

register_builtin_tools()


def _sha(raw: str) -> str:
    """对原始密钥做 sha256，与认证链 key_hash 存储一致。"""
    return hashlib.sha256(raw.encode()).hexdigest()


@pytest_asyncio.fixture(scope="session")
async def _engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


def _maker(engine):
    """从引擎构造会话工厂（expire_on_commit=False 便于读已提交字段）。"""
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def _seed(_engine):
    """种子数据：owner(admin)/集合×2/文档×3/主体 api_key_ok/sa_ok(授权 col_a)/sa_none(无授权)。"""
    maker = _maker(_engine)
    async with maker() as db:
        perm_read = Permission(code="document:read", description="", serial="PER-DOC-READ")
        perm_write = Permission(code="document:write", description="", serial="PER-DOC-WRITE")
        db.add_all([perm_read, perm_write])
        role_admin = Role(name="admin", description="", code="ROL-ADMIN")
        db.add(role_admin)
        owner = User(username="owner", email="owner@hipos.ai",
                     hashed_password=hash_password("Hipos123!"), code="USR-OWNER")
        db.add(owner)
        await db.flush()
        db.add(RolePermission(role_id=role_admin.id, permission_id=perm_read.id))
        db.add(RolePermission(role_id=role_admin.id, permission_id=perm_write.id))
        db.add(UserRole(user_id=owner.id, role_id=role_admin.id))

        col_a = Collection(name="col-a", description="授权集合")
        col_b = Collection(name="col-b", description="未授权集合")
        db.add_all([col_a, col_b])
        await db.flush()
        db.add_all([
            Document(user_id=owner.id, code="DOC-A1", filename="a1.txt", file_type="txt",
                     content="alpha", file_size=5, status="indexed", collection_id=col_a.id),
            Document(user_id=owner.id, code="DOC-A2", filename="a2.txt", file_type="txt",
                     content="beta", file_size=5, status="indexed", collection_id=col_a.id),
            Document(user_id=owner.id, code="DOC-B1", filename="b1.txt", file_type="txt",
                     content="gamma", file_size=5, status="indexed", collection_id=col_b.id),
        ])

        raw_api = "hipos-test-api-1234567890"
        api_key_ok = ApiKey(user_id=owner.id, name="api-ok",
                            key_hash=_sha(raw_api), key_prefix=raw_api[:15], scopes="*")
        raw_sa = "hipos-test-sa-1234567890"
        sa_ok = AgentServiceAccount(owner_id=owner.id, name="sa-ok",
                                    api_key_hash=_sha(raw_sa), key_prefix=raw_sa[:15], scopes="*")
        raw_sa_none = "hipos-test-sa-none-123456"
        sa_none = AgentServiceAccount(owner_id=owner.id, name="sa-none",
                                      api_key_hash=_sha(raw_sa_none),
                                      key_prefix=raw_sa_none[:15], scopes="*")
        raw_api_mgmt = "hipos-test-api-mgmt-12345"
        api_mgmt = ApiKey(user_id=owner.id, name="api-mgmt",
                          key_hash=_sha(raw_api_mgmt), key_prefix=raw_api_mgmt[:15], scopes="*")
        db.add_all([api_key_ok, sa_ok, sa_none, api_mgmt])
        await db.flush()
        db.add(CollectionAccess(collection_id=col_a.id,
                                principal_kind="api_key", principal_id=api_key_ok.id))
        db.add(CollectionAccess(collection_id=col_a.id,
                                principal_kind="agent_sa", principal_id=sa_ok.id))
        await db.commit()
    return {
        "owner_id": str(owner.id),
        "col_a": str(col_a.id),
        "col_b": str(col_b.id),
        "api_key_ok": raw_api,
        "sa_ok": raw_sa,
        "sa_none": raw_sa_none,
        "api_mgmt": raw_api_mgmt,
        "api_mgmt_id": str(api_mgmt.id),
    }


@pytest_asyncio.fixture(scope="module")
async def seed(_engine):
    return await _seed(_engine)


@pytest_asyncio.fixture(scope="module")
async def client(_engine, seed):
    maker = _maker(_engine)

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


class _RecordingRag:
    """捕获 search/query 收到的 sources 参数，返回空结果（无需真实索引）。"""

    def __init__(self) -> None:
        self.search_sources: object = None
        self.query_sources: object = None

    async def search(self, query: str, top_k: int = 5, use_rerank: bool = True,
                     sources: set[str] | None = None) -> list[dict]:
        self.search_sources = sources
        return []

    async def query(self, question: str, top_k: int = 5,
                    sources: set[str] | None = None) -> tuple[str, list[dict]]:
        self.query_sources = sources
        return "", []


def _patch_rag(monkeypatch, rag: _RecordingRag) -> None:
    """把 rag_api 模块引用的 get_rag 替换为打桩实例。"""
    monkeypatch.setattr("src.api.v1.rag_api.get_rag", lambda: rag)


def _jwt(seed: dict, roles: list[str] | None = None) -> dict:
    """站内 JWT 认证头（roles 仅入 token，实际 RBAC 由 DB 角色裁决）。"""
    return {"Authorization": f"Bearer {create_token(seed['owner_id'], roles or ['admin'])}"}


# ── collection_access CRUD ───────────────────────────────

async def test_access_crud(_engine, seed):
    """覆盖式替换/列表查询：写后读一致，重复替换幂等。"""
    maker = _maker(_engine)
    from src.crud.collection_access_repository import CollectionAccessRepository

    async with maker() as db:
        repo = CollectionAccessRepository(db)
        rows = await repo.replace_for_collection(
            UUID(seed["col_b"]), [("api_key", UUID(seed["api_mgmt_id"]))]
        )
        assert len(rows) == 1 and rows[0].principal_kind == "api_key"
        # 覆盖式：再次替换为空 → 清空
        await repo.replace_for_collection(UUID(seed["col_b"]), [])
        assert await repo.list_for_collection(UUID(seed["col_b"])) == []
        # col_a 的授权不受影响（不同集合独立）
        ids = await repo.list_collection_ids("api_key", UUID(seed["api_mgmt_id"]))
        assert ids == []


# ── 权限矩阵：站内 jwt 全量（回归现状）────────────────────

async def test_jwt_internal_full_search_sees_all(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search", headers=_jwt(seed),
                          json={"query": "x", "top_k": 3})
    assert r.status_code == 200
    assert rag.search_sources is None  # 站内不套白名单 → 全量


async def test_jwt_internal_with_collection_scoped_to_it(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search", headers=_jwt(seed),
                          json={"query": "x", "top_k": 3, "collection_id": seed["col_b"]})
    assert r.status_code == 200
    assert rag.search_sources == {"b1.txt"}


async def test_jwt_internal_nonexistent_collection_404(client, seed):
    r = await client.post("/api/v1/rag/search", headers=_jwt(seed),
                          json={"query": "x", "collection_id": str(uuid4())})
    assert r.status_code == 404


# ── 权限矩阵：外部主体仅见授权集合 ─────────────────────────

async def test_api_key_sees_only_authorized_union(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search",
                          headers={"Authorization": f"Bearer {seed['api_key_ok']}"},
                          json={"query": "x", "top_k": 5})
    assert r.status_code == 200
    assert rag.search_sources == {"a1.txt", "a2.txt"}  # 仅授权 col_a


async def test_api_key_authorized_collection_search(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search",
                          headers={"Authorization": f"Bearer {seed['api_key_ok']}"},
                          json={"query": "x", "collection_id": seed["col_a"]})
    assert r.status_code == 200
    assert rag.search_sources == {"a1.txt", "a2.txt"}


async def test_api_key_explicit_unauthorized_collection_403(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search",
                          headers={"Authorization": f"Bearer {seed['api_key_ok']}"},
                          json={"query": "x", "collection_id": seed["col_b"]})
    assert r.status_code == 403


async def test_sa_no_authorization_full_search_empty(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search",
                          headers={"Authorization": f"Bearer {seed['sa_none']}"},
                          json={"query": "x", "top_k": 5})
    assert r.status_code == 200
    assert rag.search_sources == set()  # 空白名单 → 全库检索空结果（不泄露）


async def test_sa_authorized_collection_visible(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/search",
                          headers={"Authorization": f"Bearer {seed['sa_ok']}"},
                          json={"query": "x", "collection_id": seed["col_a"]})
    assert r.status_code == 200
    assert rag.search_sources == {"a1.txt", "a2.txt"}


# ── 权限矩阵：/query 同边界 ───────────────────────────────

async def test_query_internal_full_and_authorized(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/query", headers=_jwt(seed),
                          json={"question": "x"})
    assert r.status_code == 200 and rag.query_sources is None
    r = await client.post("/api/v1/rag/query", headers=_jwt(seed),
                          json={"question": "x", "collection_id": seed["col_b"]})
    assert r.status_code == 200 and rag.query_sources == {"b1.txt"}


async def test_query_external_unauthorized_403(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/query",
                          headers={"Authorization": f"Bearer {seed['sa_none']}"},
                          json={"question": "x", "collection_id": seed["col_a"]})
    assert r.status_code == 403
    assert rag.query_sources is None


async def test_query_external_authorized_passes_sources(client, seed, monkeypatch):
    rag = _RecordingRag()
    _patch_rag(monkeypatch, rag)
    r = await client.post("/api/v1/rag/query",
                          headers={"Authorization": f"Bearer {seed['api_key_ok']}"},
                          json={"question": "x", "collection_id": seed["col_a"]})
    assert r.status_code == 200
    assert rag.query_sources == {"a1.txt", "a2.txt"}


# ── 管理端点 GET/PUT access ──────────────────────────────

async def test_access_endpoints_roundtrip(client, seed):
    grant = {"items": [{"principal_kind": "api_key",
                        "principal_id": seed["api_mgmt_id"]}]}
    r = await client.put(f"/api/v1/collections/{seed['col_b']}/access",
                         headers=_jwt(seed), json=grant)
    assert r.status_code == 200 and r.json()["total"] == 1
    got = await client.get(f"/api/v1/collections/{seed['col_b']}/access", headers=_jwt(seed))
    assert got.status_code == 200
    items = got.json()["items"]
    assert items == [{"principal_kind": "api_key", "principal_id": seed["api_mgmt_id"]}]
    # 覆盖式清空
    r = await client.put(f"/api/v1/collections/{seed['col_b']}/access",
                         headers=_jwt(seed), json={"items": []})
    assert r.status_code == 200 and r.json()["total"] == 0
    got = await client.get(f"/api/v1/collections/{seed['col_b']}/access", headers=_jwt(seed))
    assert got.json()["items"] == []


async def test_access_put_invalid_principal_400(client, seed):
    r = await client.put(f"/api/v1/collections/{seed['col_a']}/access", headers=_jwt(seed),
                         json={"items": [{"principal_kind": "api_key",
                                          "principal_id": str(uuid4())}]})
    assert r.status_code == 400


async def test_access_put_nonexistent_collection_404(client, seed):
    r = await client.put(f"/api/v1/collections/{uuid4()}/access", headers=_jwt(seed),
                         json={"items": []})
    assert r.status_code == 404


async def test_access_get_nonexistent_collection_404(client, seed):
    r = await client.get(f"/api/v1/collections/{uuid4()}/access", headers=_jwt(seed))
    assert r.status_code == 404


# ── knowledge_search 工具主体注入通道 ──────────────────────

async def test_knowledge_search_subject_injected(monkeypatch):
    """外部主体注入时，检索白名单（授权并集）到达 get_rag().search。"""
    rag = _RecordingRag()
    monkeypatch.setattr("src.rag.pipeline.get_rag", lambda: rag)

    async def _fake_resolve(_db, _s, _c):
        return {"a1.txt", "a2.txt"}

    monkeypatch.setattr(tools, "resolve_sources", _fake_resolve)
    subject = RetrievalSubject(kind="api_key", owner_user_id=uuid4(), principal_id=uuid4())
    token = retrieval_subject_var.set(subject)
    try:
        out = await registry.invoke("knowledge_search", {"query": "x", "top_k": 3})
    finally:
        retrieval_subject_var.reset(token)
    assert rag.search_sources == {"a1.txt", "a2.txt"}
    assert "没有找到" in out  # 空结果 → 明确无相关信息


async def test_knowledge_search_no_subject_full(monkeypatch):
    """站内/无注入 → 全量（sources=None），现状兼容零回归。"""
    rag = _RecordingRag()
    monkeypatch.setattr("src.rag.pipeline.get_rag", lambda: rag)
    out = await registry.invoke("knowledge_search", {"query": "x"})
    assert rag.search_sources is None
    assert "没有找到" in out


# ── workflow knowledge 节点主体叠加 ────────────────────────

async def test_workflow_knowledge_external_overlay_authorized(monkeypatch):
    from src.agent import workflow_executor as wf

    rag = _RecordingRag()
    monkeypatch.setattr("src.rag.pipeline.get_rag", lambda: rag)
    subject = RetrievalSubject(kind="agent_sa", owner_user_id=uuid4(), principal_id=uuid4())

    async def _fake_resolve(_db, _s, _c):
        return {"a1.txt", "a2.txt"}

    monkeypatch.setattr("src.services.retrieval_boundary.resolve_sources", _fake_resolve)
    context = {"_retrieval_subject": subject}
    result = await wf._exec_knowledge("n1", {"collection_id": str(uuid4()), "query": "x"},
                                      context)
    assert result["status"] == "ok" and result["count"] == 0
    assert rag.search_sources == {"a1.txt", "a2.txt"}


async def test_workflow_knowledge_external_unauthorized_empty(monkeypatch):
    from src.agent import workflow_executor as wf

    rag = _RecordingRag()
    monkeypatch.setattr("src.rag.pipeline.get_rag", lambda: rag)

    async def _deny(_db, _s, _c):
        raise CollectionNotAuthorizedError("denied")

    monkeypatch.setattr("src.services.retrieval_boundary.resolve_sources", _deny)
    subject = RetrievalSubject(kind="agent_sa", owner_user_id=uuid4(), principal_id=uuid4())
    result = await wf._exec_knowledge(
        "n1", {"collection_id": str(uuid4()), "query": "x"},
        {"_retrieval_subject": subject},
    )
    # 决策 C 工具侧：越权 → 空结果而非 error / 泄露
    assert result["status"] == "ok" and result["count"] == 0
    assert rag.search_sources == set()


# ── 自检补强（2026-09-04）：外部主体存在性 oracle 修复 + workflow agent 节点透传 ──

async def test_external_nonexistent_collection_403_not_404(client, seed):
    """外部主体显式带不存在的集合 → 403（与未授权一致），不暴露集合存在性 oracle。"""
    r = await client.post("/api/v1/rag/search",
                          headers={"Authorization": f"Bearer {seed['api_key_ok']}"},
                          json={"query": "x", "collection_id": str(uuid4())})
    assert r.status_code == 403


async def test_workflow_agent_node_inherits_subject(monkeypatch):
    """workflow 的 agent 节点透传运行主体给 ReActAgent——内部 knowledge_search 不绕白名单。

    _exec_agent 依赖 ReActAgent / 增强网关 / 独立会话，全部打桩，仅验证
    retrieval_subject 从 context 透传到 agent.run 且未执行任何真实检索。
    """
    from src.agent import workflow_executor as wf
    from src.models.collection_access import CollectionAccess  # noqa: F401  触发表注册

    captured: dict = {}

    class _FakeAgent:
        """ReActAgent 替身：记录 run 收到的 retrieval_subject，不做任何事。"""

        def __init__(self, **kwargs: object) -> None:
            captured["init_kwargs"] = kwargs

        async def run(self, user_input: str, system_prompt: str = "",
                      retrieval_subject: object = None,
                      connector_subject: object = None) -> tuple[str, int, list]:
            captured["retrieval_subject"] = retrieval_subject
            captured["connector_subject"] = connector_subject
            return ("done", 1, [])

    class _FakeSession:
        async def __aenter__(self) -> "_FakeSession":
            return self

        async def __aexit__(self, *exc: object) -> None:
            return None

    class _FakeSessionLocal:
        def __call__(self) -> _FakeSession:
            return _FakeSession()

    monkeypatch.setattr("src.agent.react_agent.ReActAgent", _FakeAgent)
    # _exec_agent 引用的是 workflow_executor 模块级名字（顶部 import 绑定），patch 源模块无效
    monkeypatch.setattr(wf, "EnhancedGateway", lambda **kw: object())
    monkeypatch.setattr(wf, "resolve_default_model", lambda db: "test-model")
    monkeypatch.setattr(wf, "AsyncSessionLocal", _FakeSessionLocal())
    async def _no_skills(*a: object, **kw: object) -> str:
        return ""
    monkeypatch.setattr(wf, "_load_skills_prompt", _no_skills)

    subject = RetrievalSubject(kind="agent_sa", owner_user_id=uuid4(), principal_id=uuid4())
    wf_id = uuid4()
    await wf._exec_agent(
        "n-agent",
        {"prompt": "检索并回答", "model": "test-model"},
        {"_retrieval_subject": subject, "_usage_workflow_id": wf_id},
    )
    # 主体已透传 → agent 节点内 knowledge_search 将套授权白名单（经 react_agent ContextVar）
    assert captured["retrieval_subject"] is subject
    # workflow 归属一并透传 → agent 节点内 call_connector_action 受本流程授权闸
    assert captured["connector_subject"] == wf_id
