"""会话级成本预算单测 —— 会话归属累计 / 开关语义 / 超限与将尽判定 / 注入文案。

共享 hipos_test PG 库（drop_all+create_all 隔离，同 test_feedback_quality 基座），
插入带 conversation_id 归属的 token_usage 行后断言聚合口径与状态判定。
"""

import uuid

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.token_tracker import FINISH_ERROR, FINISH_SUCCESS, get_session_budget_stats
from src.infra.database import Base
from src.models.system_config import SystemConfig
from src.models.token_usage import TokenUsage
from src.services.chat_service import (
    _budget_inject_text,
    budget_over_message,
    session_budget_state,
)
from tests._db import add_user

# ── DB fixture（共享 hipos_test PG 库，drop_all+create_all 隔离） ──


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


def _usage(
    conversation_id: uuid.UUID | None,
    cost: float,
    *,
    user_id: uuid.UUID | None = None,
    finish_status: str = FINISH_SUCCESS,
) -> TokenUsage:
    """构造一条记账行：conversation_id/cost 必传，user_id/finish_status 可指定。

    预算累计只算成功行且按（conversation_id, user_id）维度，默认值即常态成功行。
    """
    return TokenUsage(
        id=uuid.uuid4(), user_id=user_id, model="deepseek-v4-flash", endpoint="/chat",
        conversation_id=conversation_id, cost_estimate=cost,
        finish_status=finish_status,
    )


async def test_session_budget_stats_sums_only_own_conversation(_db):
    """累计只统计本会话行：跨会话/无归属（历史、后台）行不计入。"""
    c1, c2 = uuid.uuid4(), uuid.uuid4()
    _db.add_all([
        _usage(c1, 0.01),
        _usage(c1, 0.02),
        _usage(c2, 0.50),
        _usage(None, 9.90),  # 历史/后台调用无会话归属 → 不参与任何会话预算
    ])
    await _db.flush()
    stats = await get_session_budget_stats(_db, c1)
    assert stats["calls"] == 2
    assert abs(stats["cost"] - 0.03) < 1e-6


async def test_session_budget_state_off_when_unset(_db):
    """缺省关：system_config 无行/上限 None/0 → 返回 None（不限额不注入不提醒）。"""
    c1 = uuid.uuid4()
    assert await session_budget_state(_db, str(c1)) is None  # 无配置行
    assert await session_budget_state(_db, "") is None  # 无会话 id
    assert await session_budget_state(_db, "not-a-uuid") is None  # 非法会话 id

    _db.add(SystemConfig(id=1, chat_budget_per_session=0.0))  # 显式 0 = 关
    await _db.flush()
    assert await session_budget_state(_db, str(c1)) is None


async def test_session_budget_state_over_limit_blocks(_db):
    """累计 ≥ 上限 → over_limit=True；固定超限文案不含内部异常。"""
    c1 = uuid.uuid4()
    _db.add(SystemConfig(id=1, chat_budget_per_session=0.10))
    _db.add_all([_usage(c1, 0.06), _usage(c1, 0.05)])  # 累计 0.11 ≥ 0.10
    await _db.flush()

    state = await session_budget_state(_db, str(c1))
    assert state is not None
    assert state["over_limit"] is True
    assert state["warn"] is False
    assert abs(state["remaining"]) < 1e-9  # 剩余截为 0
    msg = budget_over_message(state)
    assert "上限" in msg and "$0.1100" in msg
    assert "Exception" not in msg


async def test_session_budget_warn_and_inject_text(_db):
    """< 上限但 ≥80% → warn=True，注入文案带收尾指示；常规档位只带已用/上限/剩余。"""
    c1, c2 = uuid.uuid4(), uuid.uuid4()
    _db.add(SystemConfig(id=1, chat_budget_per_session=0.10))
    _db.add_all([_usage(c1, 0.08)])  # 80% 将尽档
    _db.add_all([_usage(c2, 0.02)])  # 20% 常规档
    await _db.flush()

    warn = await session_budget_state(_db, str(c1))
    assert warn is not None and warn["over_limit"] is False and warn["warn"] is True
    assert warn["pct"] == 80.0
    note = _budget_inject_text(warn)
    assert note and "已用" in note and "上限" in note and "剩余" in note
    assert "预算将尽" in note  # 将尽档追加收尾指示

    normal = await session_budget_state(_db, str(c2))
    assert normal is not None and normal["warn"] is False
    normal_note = _budget_inject_text(normal)
    assert normal_note and "已用" in normal_note and "预算将尽" not in normal_note

    assert _budget_inject_text(None) is None  # 预算关不注入


async def test_session_budget_stats_excludes_error_rows(_db):
    """失败行（finish_status=error）即使带 cost 也不计入会话成本（显式 WHERE 防御）。"""
    c1 = uuid.uuid4()
    _db.add(SystemConfig(id=1, chat_budget_per_session=0.10))
    _db.add_all([
        _usage(c1, 0.02, finish_status=FINISH_SUCCESS),
        _usage(c1, 9.90, finish_status=FINISH_ERROR),  # 失败行高 cost 也须被排除
    ])
    await _db.flush()
    state = await session_budget_state(_db, str(c1))
    assert state is not None and abs(state["used"] - 0.02) < 1e-9
    assert state["over_limit"] is False


async def test_session_budget_filters_by_user(_db):
    """累计按（conversation_id, user_id）过滤 —— 冒用他人会话 id 的成本不进入本用户预算。"""
    c1 = uuid.uuid4()
    user_a, user_b = await add_user(_db), await add_user(_db)  # user_id FK → users 父行
    _db.add(SystemConfig(id=1, chat_budget_per_session=0.10))
    _db.add_all([
        _usage(c1, 0.05, user_id=user_a),
        _usage(c1, 0.09, user_id=user_b),  # 他人行若被错误计入 a，a 会累计 0.14 触发超限
    ])
    await _db.flush()
    state_a = await session_budget_state(_db, str(c1), user_a)
    assert state_a is not None and abs(state_a["used"] - 0.05) < 1e-9
    assert state_a["over_limit"] is False  # 隔离证明：a 只累计自己的行
