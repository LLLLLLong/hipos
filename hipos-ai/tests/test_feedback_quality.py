"""反馈质量聚合单测 —— 满意率/分类分布/resolved 率/逐日趋势。

共享 hipos_test PG 库（drop_all+create_all 隔离），插入 Feedback 行后调
get_quality_stats 断言聚合口径。
"""

import uuid
from datetime import timedelta

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.time_utils import utcnow
from src.core.token_tracker import get_quality_stats
from src.infra.database import Base
from src.models.conversation import Conversation, Message
from src.models.feedback import (
    CATEGORY_HALLUCINATION,
    CATEGORY_INACCURATE,
    CATEGORY_OTHER,
    CATEGORY_UNHELPFUL,
    Feedback,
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


def _feedback(rating: str, category: str | None, days_ago: int,
              resolved: bool = False, message_id: uuid.UUID | None = None) -> Feedback:
    """构造一条反馈：created_at 固定在 days_ago 天的 12:00（避开午夜边界）。"""
    ts = (utcnow() - timedelta(days=days_ago)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    return Feedback(
        id=uuid.uuid4(), rating=rating, category=category, resolved=resolved,
        created_at=ts, message_id=message_id,
    )


async def _seed(_db: AsyncSession) -> None:
    """插入 7 条跨分类/日期/评分/处理状态的反馈。"""
    rows = [
        _feedback("like", CATEGORY_HALLUCINATION, 0, resolved=True),
        _feedback("like", CATEGORY_UNHELPFUL, 0),
        _feedback("like", None, 0),
        _feedback("dislike", CATEGORY_INACCURATE, 0),
        _feedback("dislike", None, 2),
        _feedback("like", CATEGORY_OTHER, 2),
        _feedback("like", None, 4),
    ]
    _db.add_all(rows)
    await _db.flush()


async def test_quality_aggregates_counts_and_rates(_db):
    """总览：满意率 = like/(like+dislike)，resolved 率 = 已处理/总数，null 归"未分类"。"""
    await _seed(_db)
    stats = await get_quality_stats(_db, since=utcnow() - timedelta(days=6), days=7)

    assert stats["total"] == 7
    assert stats["likes"] == 5
    assert stats["dislikes"] == 2
    assert stats["satisfaction_rate"] == round(5 / 7, 4)
    assert stats["resolved_count"] == 1
    assert stats["resolved_rate"] == round(1 / 7, 4)

    # 分类分布稳定序：已知 4 类 + null(未分类) + 兜底
    cats = [b["category"] for b in stats["by_category"]]
    assert cats[:5] == [
        CATEGORY_HALLUCINATION, CATEGORY_UNHELPFUL, CATEGORY_INACCURATE,
        CATEGORY_OTHER, None,
    ]
    counts = {b["category"]: b["count"] for b in stats["by_category"]}
    assert counts == {
        CATEGORY_HALLUCINATION: 1, CATEGORY_UNHELPFUL: 1,
        CATEGORY_INACCURATE: 1, CATEGORY_OTHER: 1, None: 3,
    }


async def test_quality_by_day_and_rating_filter(_db):
    """逐日趋势：date/feedback_count/like_count/dislike_count + rating 筛选下钻。"""
    await _seed(_db)
    stats = await get_quality_stats(_db, since=utcnow() - timedelta(days=6), days=7)

    assert len(stats["by_day"]) == 7  # 完整日历，缺日 0 填充
    day = {d["date"]: d for d in stats["by_day"]}
    today = utcnow().strftime("%Y-%m-%d")
    two_days = (utcnow() - timedelta(days=2)).strftime("%Y-%m-%d")
    four_days = (utcnow() - timedelta(days=4)).strftime("%Y-%m-%d")
    assert day[today]["feedback_count"] == 4
    assert day[today]["like_count"] == 3
    assert day[today]["dislike_count"] == 1
    assert day[two_days]["feedback_count"] == 2
    assert day[two_days]["like_count"] == 1
    assert day[two_days]["dislike_count"] == 1
    assert day[four_days] == {"date": four_days, "feedback_count": 1,
                              "like_count": 1, "dislike_count": 0}

    # rating=like 下钻 → 仅好评，满意率恒 1.0
    like_only = await get_quality_stats(
        _db, since=utcnow() - timedelta(days=6), days=7, rating="like"
    )
    assert like_only["total"] == 5
    assert like_only["dislikes"] == 0
    assert like_only["satisfaction_rate"] == 1.0

    # category 下钻 → 仅命中该分类
    hallu = await get_quality_stats(
        _db, since=utcnow() - timedelta(days=6), days=7,
        category=CATEGORY_HALLUCINATION,
    )
    assert hallu["total"] == 1
    assert hallu["by_category"][0] == {"category": CATEGORY_HALLUCINATION, "count": 1}


# ── 质量归属维度下钻（model/agent，经 messages 关联） ───────────────────

async def _seed_owned(_db: AsyncSession) -> dict[str, Message]:
    """构造带归属的 assistant 消息 + 关联反馈（含 message_id 为空的"无归属"反馈）。

    Returns:
        dict: 消息引用表（供测试选择哪条消息被点赞/差评）。
    """
    conv = Conversation(id=uuid.uuid4(), user_id=await add_user(_db), title="t")
    _db.add(conv)
    await _db.flush()
    msgs = {
        "chat": Message(id=uuid.uuid4(), conversation_id=conv.id, role="assistant",
                        content="a", model="deepseek-v4-flash", agent=None),
        "agent": Message(id=uuid.uuid4(), conversation_id=conv.id, role="assistant",
                         content="b", model="deepseek-v4-pro", agent="analysis"),
        "pure": Message(id=uuid.uuid4(), conversation_id=conv.id, role="assistant",
                        content="c", model="deepseek-v4-pro", agent=None),
    }
    _db.add_all(msgs.values())
    await _db.flush()
    rows = [
        _feedback("like", None, 0, message_id=msgs["chat"].id),
        _feedback("dislike", None, 0, message_id=msgs["chat"].id),
        _feedback("like", None, 0, message_id=msgs["agent"].id),
        _feedback("dislike", None, 0, message_id=msgs["pure"].id),
        # message_id 空（消息已删 SET NULL / 历史无归属）→ 归 "_unknown"
        _feedback("like", None, 0),
        _feedback("dislike", None, 0, resolved=True),
    ]
    _db.add_all(rows)
    await _db.flush()
    return msgs


def _group_map(stats: dict) -> dict[str, dict]:
    """groups 列表按 key 归字典，便于断言（同名 key 含被删消息/列空合并桶）。"""
    assert stats["dimension"] in ("model", "agent")
    return {g["key"]: g for g in stats["groups"]}


async def test_quality_group_by_model(_db):
    """group_by=model：按 assistant 生成模型名分组；无消息归属（message_id 空）归 _unknown。"""
    await _seed_owned(_db)
    stats = await get_quality_stats(
        _db, since=utcnow() - timedelta(days=6), days=7, group_by="model"
    )
    assert stats["total"] == 6
    g = _group_map(stats)
    assert set(g) == {"deepseek-v4-flash", "deepseek-v4-pro", "_unknown"}
    assert g["deepseek-v4-flash"]["feedback_count"] == 2
    assert g["deepseek-v4-flash"]["likes"] == 1
    assert g["deepseek-v4-flash"]["dislikes"] == 1
    assert g["deepseek-v4-pro"] == {
        "key": "deepseek-v4-pro", "feedback_count": 2,
        "likes": 1, "dislikes": 1, "satisfaction_rate": 0.5,
        "resolved_count": 0, "resolved_rate": 0.0,
    }
    # message_id 空反馈：like + dislike(resolved) → 并归 _unknown
    assert g["_unknown"]["feedback_count"] == 2
    assert g["_unknown"]["resolved_count"] == 1
    assert g["_unknown"]["resolved_rate"] == 0.5
    # 排序：按 feedback_count 降序
    counts = [x["feedback_count"] for x in stats["groups"]]
    assert counts == sorted(counts, reverse=True)


async def test_quality_group_by_agent(_db):
    """group_by=agent：agent=analysis 独立成组；纯 LLM(列空)与 message_id 空合并归 _unknown。"""
    await _seed_owned(_db)
    stats = await get_quality_stats(
        _db, since=utcnow() - timedelta(days=6), days=7, group_by="agent"
    )
    g = _group_map(stats)
    assert g["analysis"] == {
        "key": "analysis", "feedback_count": 1,
        "likes": 1, "dislikes": 0, "satisfaction_rate": 1.0,
        "resolved_count": 0, "resolved_rate": 0.0,
    }
    # 纯 LLM（chat + pure 两消息 agent 列空）3 条 + message_id 空 2 条 → 5 条全归 _unknown
    assert g["_unknown"]["feedback_count"] == 5
    assert g["_unknown"]["likes"] == 2
    assert g["_unknown"]["dislikes"] == 3
    assert g["_unknown"]["resolved_count"] == 1
    # 总览 keys 不因 group_by 改变
    assert stats["likes"] == 3 and stats["dislikes"] == 3


async def test_quality_group_by_respects_filters(_db):
    """group_by 与 rating 过滤叠加：每组仅统计命中 dislike 的反馈。"""
    await _seed_owned(_db)
    stats = await get_quality_stats(
        _db, since=utcnow() - timedelta(days=6), days=7,
        rating="dislike", group_by="model",
    )
    g = _group_map(stats)
    # dislike：chat 1 + reasoner 1(pure) + 无归属 1
    assert g["deepseek-v4-flash"]["dislikes"] == 1
    assert g["deepseek-v4-flash"]["likes"] == 0
    assert g["deepseek-v4-pro"]["feedback_count"] == 1
    assert g["_unknown"]["feedback_count"] == 1
    assert g["_unknown"]["resolved_count"] == 1
