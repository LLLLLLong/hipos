"""成本计价单测 —— 唯一价源 = DB gateway_config.model_pricing，内置表回落/seed 源。

覆盖：estimate_cost 价源优先级（DB 优先 → 内置回落 → 双 miss 记 0）、log_usage
接线（DB 价生效/空库回落内置/0-token 免 DB 读）、seed 计价 merge 幂等（不覆盖管理员手改）。
共享 hipos_test PG 库（drop_all+create_all 隔离）。
"""

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.token_tracker import log_usage
from src.crud.model_config_repository import ModelConfigRepository
from src.infra.database import Base
from src.models.token_usage import BUILTIN_PRICING, TokenUsage
from src.seed import ensure_gateway_pricing

P1M = 1_000_000


@pytest_asyncio.fixture
async def _db(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        yield db
    await engine.dispose()


async def _last_usage(db: AsyncSession) -> TokenUsage:
    rows = (await db.execute(select(TokenUsage))).scalars().all()
    return rows[-1]


# ── estimate_cost 纯函数：价源优先级 ──────────────────────────

def test_db_price_wins_over_builtin():
    """DB model_pricing 命中用 DB 价（input/output 键生效）。"""
    pricing = {"deepseek-v4-flash": {"input": 1.0, "output": 2.0}}
    assert TokenUsage.estimate_cost(
        "deepseek-v4-flash", P1M, P1M, pricing=pricing
    ) == 3.0


def test_db_custom_model_price_used():
    """内置表没有的自定义模型，DB 配价即生效（不再回退 deepseek 假价）。"""
    pricing = {"my-custom-model": {"input": 5.0, "output": 10.0}}
    assert TokenUsage.estimate_cost(
        "my-custom-model", P1M, P1M, pricing=pricing
    ) == 15.0


def test_missing_db_falls_back_to_builtin():
    """DB 缺该模型价 → 回落内置表（deepseek-v4-flash 内置价 $0.28/$0.42 生效）。"""
    assert TokenUsage.estimate_cost("deepseek-v4-flash", 500_000, P1M) == 0.56


def test_claude_sonnet_in_builtin():
    """claude-sonnet 已补内置价（$3/$15 per 1M）——无 DB 也不记 0。"""
    assert TokenUsage.estimate_cost("claude-sonnet-4-20250514", P1M, P1M) == 18.0


def test_unknown_model_records_zero():
    """DB 与内置双 miss（未知模型）→ 记 0.0，修掉无依据的兜底假价。"""
    assert TokenUsage.estimate_cost("no-such-model", P1M, P1M) == 0.0
    assert TokenUsage.estimate_cost("no-such-model", P1M, P1M, pricing={}) == 0.0


def test_legacy_prompt_completion_keys_tolerated():
    """管理员误存旧键 {prompt, completion} → 双键兼容读取不炸。"""
    pricing = {"legacy-model": {"prompt": 1.0, "completion": 2.0}}
    assert TokenUsage.estimate_cost("legacy-model", P1M, P1M, pricing=pricing) == 3.0


# ── log_usage 接线：DB 价源落地 ─────────────────────────────

async def test_log_usage_uses_db_pricing(_db):
    """真实计费调用：DB 配价的自定义模型 cost_estimate 取 DB 价（非 0/非 deepseek 价）。"""
    await ModelConfigRepository(_db).save_gateway_config(
        model_pricing={"my-custom-model": {"input": 5.0, "output": 10.0}}
    )
    await _db.flush()

    await log_usage(_db, model="my-custom-model", prompt_tokens=P1M, completion_tokens=P1M)
    row = await _last_usage(_db)
    assert row.cost_estimate == 15.0


async def test_log_usage_empty_db_falls_back_builtin(_db):
    """gateway_config 无价 → 回落内置表，deepseek-v4-flash 正常计费。"""
    await log_usage(_db, model="deepseek-v4-flash", prompt_tokens=500_000, completion_tokens=P1M)
    row = await _last_usage(_db)
    assert row.cost_estimate == 0.56


async def test_log_usage_zero_token_skips_db_read(_db):
    """0-token 行（失败/cache-hit）免 DB 读记 0——未知模型也不触发计价。"""
    await log_usage(_db, model="no-such-model", prompt_tokens=0, completion_tokens=0)
    row = await _last_usage(_db)
    assert row.cost_estimate == 0.0


# ── seed 计价 merge 幂等 ─────────────────────────────────────

async def test_ensure_gateway_pricing_fills_missing(_db):
    """空 DB → 补入全部内置价。"""
    await ensure_gateway_pricing(_db)
    cfg = await ModelConfigRepository(_db).get_gateway_config()
    pricing = cfg.model_pricing or {}
    assert pricing.get("deepseek-v4-flash") == BUILTIN_PRICING["deepseek-v4-flash"]
    assert "claude-sonnet-4-20250514" in (cfg.model_pricing or {})


async def test_ensure_gateway_pricing_keeps_admin_value(_db):
    """管理员已手改价 → 幂等 merge 不覆盖（缺键才补）。"""
    await ModelConfigRepository(_db).save_gateway_config(
        model_pricing={"deepseek-v4-flash": {"input": 9.9, "output": 9.9}}
    )
    await _db.flush()
    await ensure_gateway_pricing(_db)
    cfg = await ModelConfigRepository(_db).get_gateway_config()
    pricing = cfg.model_pricing or {}
    assert pricing["deepseek-v4-flash"] == {"input": 9.9, "output": 9.9}  # 未覆盖
    assert "gpt-4o" in pricing  # 缺键已补
