"""用量端点契约测试 —— GET /api/v1/usage/principals。

owner 自看（默认）+ admin 跨用户（user_id 参数）门禁 + 凭证已删行跳过：
- owner 视图只含自己名下的 api_key/SA 聚合，不含他人凭证、已删凭证、站内无主体行
- admin 传他人 user_id → 跨用户返回该用户名下用量
- 非 admin 传他人 user_id → 403（detail 含"仅管理员"）
- 凭证已删但 usage 行保留 → 无展示字段，聚合项跳过

共享 hipos_test PostgreSQL 库 + app.dependency_overrides[get_db]。
"""

import os
import uuid

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.security import create_token, hash_password
from src.core.time_utils import utcnow
from src.core.token_tracker import FINISH_ERROR, FINISH_SUCCESS
from src.infra.database import Base, get_db
from src.main import app
from src.models.api_key import ApiKey
from src.models.rbac import Role
from src.models.service_account import AgentServiceAccount
from src.models.token_usage import TokenUsage
from src.models.user import User


def _auth(user_id: str, roles: list[str] | None = None) -> dict:
    return {"Authorization": f"Bearer {create_token(user_id, roles or ['user'])}"}


@pytest_asyncio.fixture(scope="module")
async def engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


def _usage(principal_kind: str | None, principal_id: uuid.UUID | None,
           total: int, cost: float, finish: str = FINISH_SUCCESS) -> TokenUsage:
    """构造 TokenUsage 行：显式挂 principal，created_at 落在当前窗口内。"""
    return TokenUsage(
        id=uuid.uuid4(), user_id=None, model="deepseek-v4-flash", endpoint="/chat",
        principal_kind=principal_kind, principal_id=principal_id,
        total_tokens=total, cost_estimate=cost, finish_status=finish,
        created_at=utcnow(),
    )


@pytest_asyncio.fixture(scope="module")
async def seeded(engine):
    """owner（含 A:key + S:SA）、other（含 B:key）、admin；usage 行跨多主体。"""
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    owner_id, other_id, admin_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    ka, kb, kx = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()  # kx=已删凭证
    sa_id = uuid.uuid4()
    async with maker() as db:
        db.add(User(username="usage_owner", email="o@hipos.ai",
                    hashed_password=hash_password("Hipos123!"), code="USR-UO", id=owner_id))
        db.add(User(username="usage_other", email="t@hipos.ai",
                    hashed_password=hash_password("Hipos123!"), code="USR-UT", id=other_id))
        admin = User(username="usage_admin", email="a@hipos.ai",
                     hashed_password=hash_password("Hipos123!"), code="USR-UA", id=admin_id)
        admin.roles.append(Role(code="ADMIN", name="admin"))
        db.add(admin)
        # 凭证：A/S 归 owner，B 归 other
        db.add(ApiKey(id=ka, user_id=owner_id, name="开发密钥", key_hash="h" * 64,
                      key_prefix="sk-test1", scopes="*"))
        db.add(AgentServiceAccount(id=sa_id, owner_id=owner_id, name="值守 Bot",
                                   api_key_hash="s" * 64, key_prefix="hipos-sa-01"))
        db.add(ApiKey(id=kb, user_id=other_id, name="他人密钥", key_hash="o" * 64,
                      key_prefix="sk-test2", scopes="*"))
        # 用量行：ka 2 成功 + 1 失败；sa1 1；kb 1；kx(已删凭证) 1；站内无主体 1
        db.add(_usage("api_key", ka, 1000, 0.01))
        db.add(_usage("api_key", ka, 0, 0.0, finish=FINISH_ERROR))
        db.add(_usage("agent_sa", sa_id, 500, 0.005))
        db.add(_usage("api_key", kb, 200, 0.002))
        db.add(_usage("api_key", kx, 300, 0.003))  # 凭证行不存在 → 展示层跳过
        db.add(_usage(None, None, 9000, 0.09))     # 站内调用 → 不入 principal 聚合
        await db.commit()
    return {"owner": str(owner_id), "other": str(other_id), "admin": str(admin_id),
            "ka": str(ka), "sa": str(sa_id), "kb": str(kb)}


@pytest_asyncio.fixture(scope="module")
async def client(engine):
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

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


# ── owner 自看（默认） ──────────────────────────────────────────────────────

async def test_owner_sees_own_principals_aggregated(client, seeded):
    r = await client.get("/api/v1/usage/principals", headers=_auth(seeded["owner"]))
    assert r.status_code == 200
    body = r.json()
    # 只含 owner 名下 ka(2 次, 1 失败) + sa(1 次)：他人/已删/站内行均不含
    assert {i["principal_id"] for i in body["items"]} == {seeded["ka"], seeded["sa"]}
    by_kind = {i["principal_kind"]: i for i in body["items"]}
    key = by_kind["api_key"]
    assert key["name"] == "开发密钥" and key["key_prefix"] == "sk-test1"
    assert key["calls"] == 2 and key["error_calls"] == 1
    assert key["tokens"] == 1000
    assert abs(key["cost"] - 0.01) < 1e-4
    sa = by_kind["agent_sa"]
    assert sa["name"] == "值守 Bot" and sa["calls"] == 1 and sa["tokens"] == 500
    assert abs(sa["cost"] - 0.005) < 1e-4
    # total：跨 owner 名下全部凭证累计
    assert body["total"]["calls"] == 3 and body["total"]["error_calls"] == 1
    assert body["total"]["tokens"] == 1500
    assert abs(body["total"]["cost"] - 0.015) < 1e-4
    assert body["days"] == 30


async def test_usage_requires_auth(client):
    r = await client.get("/api/v1/usage/principals")
    assert r.status_code == 401


# ── admin 跨用户 ────────────────────────────────────────────────────────────

async def test_admin_can_query_other_user_usage(client, seeded):
    r = await client.get(
        "/api/v1/usage/principals",
        params={"user_id": seeded["owner"]},
        headers=_auth(seeded["admin"], roles=["admin"]),
    )
    assert r.status_code == 200
    body = r.json()
    # admin 视角返回 owner 名下凭证用量（与 owner 自看同集）
    assert {i["principal_id"] for i in body["items"]} == {seeded["ka"], seeded["sa"]}


async def test_admin_self_query_without_credentials_returns_empty(client, seeded):
    # admin 名下有角色无凭证 → 传自身 user_id 返回空集而非报错
    r = await client.get(
        "/api/v1/usage/principals",
        params={"user_id": seeded["admin"]},
        headers=_auth(seeded["admin"], roles=["admin"]),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["items"] == []
    assert body["total"] == {"calls": 0, "error_calls": 0, "tokens": 0, "cost": 0.0}


async def test_non_admin_cannot_query_other_user_usage(client, seeded):
    r = await client.get(
        "/api/v1/usage/principals",
        params={"user_id": seeded["other"]},
        headers=_auth(seeded["owner"]),
    )
    assert r.status_code == 403
    assert "仅管理员" in r.json()["detail"]
