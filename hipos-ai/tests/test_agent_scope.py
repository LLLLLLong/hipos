"""agent run 面 scope 收口端点级证据 —— ASGITransport + 共享 hipos_test PG 库。

/run·/supervisor 已挂 require_scope("agent","write")，本文件证明真实挂载收口：
- API Key scope 不含 agent:write → POST /api/v1/agent/run 依赖层 403（不触函数体）
- Agent SA 默认面契约已联动扩 agent:write → 放行进入 handler（monkeypatch 短路模型解析）
- JWT 站内用户 → scope 短路放行（访问权由登录身份决定，非 403）

放行面均 monkeypatch agent_api.resolve_default_model 抛 599 stub：请求若能抵达
handler 即返回 599（而非依赖层 403），避免 handler 真调 LLM/网关。
"""

import hashlib
import os
import uuid

# conftest 已注入；此处再防御一次，保证本文件单独运行时 JWT 可用
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.v1 import agent_api
from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.api_key import ApiKey
from src.models.service_account import AgentServiceAccount
from src.models.user import User

# 新默认 SA scope 契约（联动扩 agent:write —— 与 schema/model/deps 兜底同串）
DEFAULT_SA_SCOPES = "conversation:read,chat:write,agent:write"
NARROW_SCOPES = "conversation:read,chat:write"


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


@pytest_asyncio.fixture(scope="session")
async def seeded(_engine):
    """owner 用户 + 窄 API Key（无 agent:write）+ 窄/全 SA（对比收口契约）。"""
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    narrow_key = "hipos-test-agent-narrow-key-01"
    narrow_sa = "hipos-sa-e2e-narrow-scope-00001"
    full_sa = "hipos-sa-e2e-full-scope-0000001"
    async with maker() as db:
        db.add(User(username="agentowner", email="agentowner@hipos.ai",
                    hashed_password=hash_password("Hipos123!"), code="USR-AGENT", id=user_id))
        await db.flush()
        db.add_all([
            ApiKey(user_id=user_id, name="narrow-key",
                   key_hash=_sha(narrow_key), key_prefix=narrow_key[:15], scopes=NARROW_SCOPES),
            AgentServiceAccount(owner_id=user_id, name="narrow-sa",
                                api_key_hash=_sha(narrow_sa), key_prefix=narrow_sa[:15],
                                scopes=NARROW_SCOPES, is_active=True),
            AgentServiceAccount(owner_id=user_id, name="full-sa-default-contract",
                                api_key_hash=_sha(full_sa), key_prefix=full_sa[:15],
                                scopes=DEFAULT_SA_SCOPES, is_active=True),
        ])
        await db.commit()
    return {"user_id": str(user_id), "narrow_key": narrow_key,
            "narrow_sa": narrow_sa, "full_sa": full_sa}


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


async def _run(client: AsyncClient, token: str) -> int:
    """POST /agent/run 返回状态码。"""
    r = await client.post(
        "/api/v1/agent/run",
        headers={"Authorization": f"Bearer {token}"},
        json={"input": "hello"},
    )
    return r


async def test_api_key_without_agent_write_is_403(client, seeded):
    """窄 scope（无 agent:write）API Key：依赖层 403，detail 点明缺 agent:write。"""
    r = await _run(client, seeded["narrow_key"])
    assert r.status_code == 403
    assert "agent:write" in r.json()["detail"]


async def test_sa_without_agent_write_is_403(client, seeded):
    """窄 scope Agent SA（未声明 agent:write）：同样被收口 403。"""
    r = await _run(client, seeded["narrow_sa"])
    assert r.status_code == 403
    assert "agent:write" in r.json()["detail"]


async def test_sa_with_default_contract_passes_gate(client, seeded, monkeypatch):
    """新默认契约 SA（含 agent:write）放行进入 handler —— stub 短路模型解析返回 599。"""

    async def _stub_model(db):
        raise HTTPException(status_code=599, detail="stub-model")

    monkeypatch.setattr(agent_api, "resolve_default_model", _stub_model)
    r = await _run(client, seeded["full_sa"])
    assert r.status_code == 599  # 抵达 handler（依赖层未 403），短路点后抛 stub


async def test_jwt_user_passes_gate_unrestricted(client, seeded, monkeypatch):
    """JWT 站内用户：scope 短路放行（访问权由登录身份决定），非 403。"""

    async def _stub_model(db):
        raise HTTPException(status_code=599, detail="stub-model")

    monkeypatch.setattr(agent_api, "resolve_default_model", _stub_model)
    token = create_token(seeded["user_id"], ["user"])
    r = await _run(client, token)
    assert r.status_code == 599
