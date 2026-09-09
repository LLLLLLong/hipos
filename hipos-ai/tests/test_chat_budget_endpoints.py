"""会话预算端点契约测试 —— 超限拦截的真实响应结构（补端点级覆盖）。

覆盖 chat 两个写端点超限分支（预算已启用且累计 ≥ 上限时，不调模型直接拦截）：
- POST /api/v1/chat/generate → 200 + ChatResponse.budget.over_limit + 固定超限文案
- POST /api/v1/chat（SSE 流）→ content 文案 → budget 事件（over_limit）→ stop → [DONE]

通过 app.dependency_overrides 将 get_db 指向共享 hipos_test PG 库。
"""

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
from src.models.system_config import SystemConfig
from src.models.token_usage import TokenUsage
from src.models.user import User


def _auth(user_id: str) -> dict:
    roles = ["user"]
    return {"Authorization": f"Bearer {create_token(user_id, roles)}"}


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
    """用户 + 启用预算（上限 $0.01）+ 一条归属该会话的成本 $0.02（已超限）。"""
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    async with maker() as db:
        db.add(User(username="budgeter", email="budgeter@hipos.ai",
                    hashed_password=hash_password("Hipos123!"), code="USR-BUDGET", id=user_id))
        await db.flush()
        db.add(SystemConfig(id=1, chat_budget_per_session=0.01))
        db.add(TokenUsage(id=uuid.uuid4(), user_id=user_id, model="deepseek-v4-flash",
                          endpoint="/chat", conversation_id=conv_id,
                          cost_estimate=0.02, finish_status="success"))
        await db.commit()
    return {"user_id": str(user_id), "conv_id": str(conv_id)}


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


# ── 非流式：超限拦截返回固定文案 + budget 状态，不调模型 ──────────────────

async def test_generate_over_limit_returns_budget_message(client, seeded):
    r = await client.post(
        "/api/v1/chat/generate",
        headers=_auth(seeded["user_id"]),
        json={"conversation_id": seeded["conv_id"],
              "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 200
    body = r.json()
    # 固定超限文案（不泄露内部异常）承载在 content
    assert "已达成本上限" in body["content"]
    # budget 状态回传：启用、累计 $0.02 ≥ 上限 $0.01、超限标记为真
    budget = body["budget"]
    assert budget is not None
    assert budget["enabled"] is True
    assert budget["over_limit"] is True
    assert abs(budget["used"] - 0.02) < 1e-6
    assert abs(budget["limit"] - 0.01) < 1e-6


# ── 流式：超限序列 = content 文案 → budget 事件 → stop → [DONE] ─────────

async def test_chat_stream_over_limit_emits_budget_event(client, seeded):
    r = await client.post(
        "/api/v1/chat",
        headers=_auth(seeded["user_id"]),
        json={"conversation_id": seeded["conv_id"],
              "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r.status_code == 200
    text = r.text
    # 首个 content chunk 承载固定超限文案
    assert "已达成本上限" in text
    # budget 事件每轮一次、over_limit 标记为真（json.dumps 默认冒号后带空格）
    assert '"type": "budget"' in text
    assert '"over_limit": true' in text
    assert '"enabled": true' in text
    # SSE 以 [DONE] 正常收尾（超限是受控响应，非错误中断）
    assert "[DONE]" in text
