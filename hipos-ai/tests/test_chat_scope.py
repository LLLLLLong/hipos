"""chat scope 收口端点级证据 —— ASGITransport + 共享 hipos_test PG 库。

mock 单测只证明 require_scope 判定逻辑；本文件证明 chat.py 真实挂载收口：
- API Key scope 不含 chat:write → POST /api/v1/chat/generate 依赖层 403（不触函数体）
- API Key scope="*"（owner 实时角色代理，owner 持 chat:write）→ 放行进入 handler
- JWT 站内用户 → scope 短路放行（访问权由登录身份决定，非 403）

预算超限短路（chat_budget ≥ 累计成本）使 handler 走不调模型的路径返回固定文案，
通过侧用例无需 mock LLM 网关（基建同 test_chat_budget_endpoints.py）。
"""

import hashlib
import os
import uuid

# conftest 已注入；此处再防御一次，保证本文件单独运行时 JWT 可用
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.api_key import ApiKey
from src.models.rbac import Permission, Role, RolePermission, UserRole
from src.models.system_config import SystemConfig
from src.models.token_usage import TokenUsage
from src.models.user import User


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
    """owner（带 chat 角色）+ 两枚 API Key（read-only/full）+ 启用预算 + 超限成本。

    统一裁决：api_key capability = owner 实时角色码 ∩ 声明窗口。owner 须持
    chat:read/chat:write 角色能力，"*" 声明才有可代理能力（key ≤ owner 恒成立）。
    """
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    read_only = "hipos-test-chat-read-12345"
    full = "hipos-test-chat-full-12345"
    async with maker() as db:
        owner = User(username="keyowner", email="keyowner@hipos.ai",
                     hashed_password=hash_password("Hipos123!"), code="USR-KEY", id=user_id)
        db.add(owner)
        await db.flush()
        chat_perm = Permission(code="chat:write", description="发送对话消息",
                               serial="PER-TEST-CHATWRITE")
        read_perm = Permission(code="chat:read", description="查看对话消息",
                               serial="PER-TEST-CHATREAD")
        db.add_all([chat_perm, read_perm])
        role = Role(name="user", description="测试聊天角色", code="ROL-TEST-CHATUSER")
        db.add(role)
        await db.flush()
        db.add_all([
            RolePermission(role_id=role.id, permission_id=chat_perm.id),
            RolePermission(role_id=role.id, permission_id=read_perm.id),
            UserRole(user_id=owner.id, role_id=role.id),
        ])
        db.add_all([
            ApiKey(user_id=user_id, name="read-only",
                   key_hash=_sha(read_only), key_prefix=read_only[:15], scopes="chat:read"),
            ApiKey(user_id=user_id, name="full",
                   key_hash=_sha(full), key_prefix=full[:15], scopes="*"),
        ])
        db.add(SystemConfig(id=1, chat_budget_per_session=0.01))
        db.add(TokenUsage(id=uuid.uuid4(), user_id=user_id, model="deepseek-v4-flash",
                          endpoint="/chat", conversation_id=conv_id,
                          cost_estimate=0.02, finish_status="success"))
        await db.commit()
    return {"user_id": str(user_id), "conv_id": str(conv_id),
            "read_only": read_only, "full": full}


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


async def test_api_key_missing_chat_write_scope_is_403(client, seeded):
    """scope=chat:read 的 key：依赖层 403，detail 点明缺 chat:write。"""
    r = await client.post(
        "/api/v1/chat/generate",
        headers={"Authorization": f"Bearer {seeded['read_only']}"},
        json={"conversation_id": seeded["conv_id"],
              "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 403
    assert "chat:write" in r.json()["detail"]


async def test_api_key_wildcard_passes_gate_reaches_handler(client, seeded):
    """scope='*' 的 key（owner 代理 chat:write 角色）：闸放行，handler 走预算超限短路。"""
    r = await client.post(
        "/api/v1/chat/generate",
        headers={"Authorization": f"Bearer {seeded['full']}"},
        json={"conversation_id": seeded["conv_id"],
              "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 200
    assert "已达成本上限" in r.json()["content"]


async def test_jwt_user_passes_gate_unrestricted(client, seeded):
    """JWT 站内用户：scope 短路放行（访问权由登录身份决定），非 403。"""
    r = await client.post(
        "/api/v1/chat/generate",
        headers={"Authorization": f"Bearer {create_token(seeded['user_id'], ['user'])}"},
        json={"conversation_id": seeded["conv_id"],
              "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 200
    assert "已达成本上限" in r.json()["content"]
