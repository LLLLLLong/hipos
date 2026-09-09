"""用量主体记账单测 —— log_usage 经 ContextVar 落 principal 列 + 聚合 helper。

不经过 HTTP（无认证层），手动 set_usage_principal 模拟认证注入，验证：
- 注入 api_key/agent_sa → TokenUsage.principal_kind/principal_id 正确落列
- 无注入（站内 JWT/后台）→ 两列留 None
- get_principal_usage_stats：按 principal 聚合数字正确（含失败行计 error_calls、
  成功行计 tokens/cost、窗口过滤、空入参短路）

共享 hipos_test PostgreSQL 库，不触碰 dev 库。
"""

import os
import uuid
from datetime import timedelta

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.time_utils import utcnow
from src.core.token_tracker import (
    FINISH_ERROR,
    FINISH_SUCCESS,
    get_principal_usage_stats,
    log_usage,
)
from src.core.usage_context import set_usage_principal, usage_principal_var
from src.infra.database import Base
from src.models.token_usage import TokenUsage
from tests._db import add_user


@pytest_asyncio.fixture(scope="module")
async def engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="module")
async def dbmaker(engine):
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def _record(**overrides) -> TokenUsage:
    """构造一条可直接落库的 TokenUsage 行（默认站内无凭证主体）。"""
    defaults = {
        "id": uuid.uuid4(), "user_id": None, "model": "deepseek-v4-flash", "endpoint": "/chat",
        "prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
        "cost_estimate": 0.001, "finish_status": FINISH_SUCCESS,
        "created_at": utcnow(),
    }
    defaults.update(overrides)
    return TokenUsage(**defaults)


# ── log_usage 主体落列 ──────────────────────────────────────────────────────

async def test_log_usage_captures_api_key_principal(dbmaker):
    key_id = uuid.uuid4()
    token = usage_principal_var.set(("api_key", str(key_id)))
    try:
        async with dbmaker() as db:
            user_id = await add_user(db)  # user_id FK → users 父行
            await log_usage(db, user_id=user_id, model="deepseek-v4-flash", endpoint="/chat",
                            prompt_tokens=100, completion_tokens=50, cost=0.001)
            await db.commit()
    finally:
        usage_principal_var.reset(token)

    async with dbmaker() as db:
        row = (await db.execute(
            select(TokenUsage).where(TokenUsage.principal_id == key_id)
        )).scalar_one()
    assert row.principal_kind == "api_key"
    assert row.principal_id == key_id
    assert row.user_id == user_id  # owner 归属仍保留（站内/凭证双维度共存）


async def test_log_usage_captures_agent_sa_principal(dbmaker):
    sa_id = uuid.uuid4()
    token = usage_principal_var.set(("agent_sa", str(sa_id)))
    try:
        async with dbmaker() as db:
            await log_usage(db, endpoint="/agent/run", prompt_tokens=10, cost=0.0001)
            await db.commit()
    finally:
        usage_principal_var.reset(token)

    async with dbmaker() as db:
        row = (await db.execute(
            select(TokenUsage).where(TokenUsage.principal_id == sa_id)
        )).scalar_one()
    assert row.principal_kind == "agent_sa"
    assert row.principal_id == sa_id


async def test_log_usage_without_principal_is_null(dbmaker):
    # 无注入（站内 JWT / webhook / 定时后台）→ 两列留空，不归属任何凭证
    async with dbmaker() as db:
        await log_usage(db, model="deepseek-v4-pro", endpoint="/chat", cost=0.002)
        await db.commit()

    async with dbmaker() as db:
        row = (await db.execute(
            select(TokenUsage).where(
                TokenUsage.model == "deepseek-v4-pro",
                TokenUsage.principal_id.is_(None),
            )
        )).scalar_one()
    assert row.principal_kind is None
    assert row.principal_id is None


def test_set_usage_principal_rejects_unknown_kind():
    with pytest.raises(AssertionError):
        set_usage_principal("jwt", str(uuid.uuid4()))


# ── get_principal_usage_stats 聚合 ──────────────────────────────────────────

async def test_stats_aggregates_by_principal(dbmaker):
    ka, kb, deleted = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    now = utcnow()
    async with dbmaker() as db:
        # ka：2 次成功 + 1 次失败 → calls=3, error_calls=1, tokens/cost 仅成功累积
        db.add(_record(principal_kind="api_key", principal_id=ka,
                       total_tokens=1000, cost_estimate=0.01, created_at=now))
        db.add(_record(principal_kind="api_key", principal_id=ka,
                       total_tokens=2000, cost_estimate=0.02, created_at=now))
        db.add(_record(principal_kind="api_key", principal_id=ka,
                       total_tokens=0, cost_estimate=0.0, finish_status=FINISH_ERROR,
                       created_at=now))
        # kb：1 次成功
        db.add(_record(principal_kind="api_key", principal_id=kb,
                       total_tokens=500, cost_estimate=0.005, created_at=now))
        # deleted 凭证：有行但凭证已删 —— 聚合仍应计（展示层跳过）
        db.add(_record(principal_kind="api_key", principal_id=deleted,
                       total_tokens=300, cost_estimate=0.003, created_at=now))
        # 窗口外（60 天前）：不应计入
        db.add(_record(principal_kind="api_key", principal_id=ka,
                       total_tokens=9000, cost_estimate=0.09,
                       created_at=now - timedelta(days=60)))
        # 站内无主体：不入 principal 聚合
        db.add(_record(total_tokens=8000, cost_estimate=0.08, created_at=now))
        await db.commit()

    async with dbmaker() as db:
        stats = await get_principal_usage_stats(db, [ka, kb, deleted], days=30)

    by_id = {uuid.UUID(i["principal_id"]): i for i in stats["items"]}
    assert set(by_id) == {ka, kb, deleted}  # 站内 None 行与窗口外行均不入
    a = by_id[ka]
    assert a["calls"] == 3
    assert a["error_calls"] == 1
    assert a["tokens"] == 3000  # 失败行 0-token 不计
    assert abs(a["cost"] - 0.03) < 1e-4  # 同上
    b = by_id[kb]
    assert b["calls"] == 1 and b["error_calls"] == 0 and b["tokens"] == 500
    # calls 降序：ka(3) 在 kb(1)/deleted(1) 前
    assert [i["principal_id"] for i in stats["items"]][0] == str(ka)


async def test_stats_empty_input_short_circuits(dbmaker):
    async with dbmaker() as db:
        stats = await get_principal_usage_stats(db, [], days=30)
    assert stats == {"items": [], "days": 30}
