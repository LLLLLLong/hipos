"""对话消息持久化测试 —— think_content/steps 落库、消息稳定排序、轨迹转换。

覆盖缺陷修复：
- 重开对话丢失思考过程：agent 模式轨迹随 persist 写入，_msg_dict 返回新字段
- 重开对话顺序错乱：写入端为每条消息分配会话内递增 seq（user=N、assistant=N+1），
  list_messages 按 seq 排序即正确时间线——同事务 pair 的 created_at 相同，顺序靠 seq
  落定而非时间戳；未赋序历史回退 created_at+role 兜底
"""

import uuid
from datetime import datetime

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.v1.chat_api import _agent_persist_payload
from src.api.v1.conversations_api import _msg_dict, _msg_sort_key
from src.crud.conversation_repository import ConversationRepository
from src.infra.database import Base
from src.models.conversation import Conversation, Message
from src.models.user import User
from src.services.chat_service import persist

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


# ── _msg_dict 新字段 ─────────────────────────────────────


def test_msg_dict_includes_think_and_steps():
    """_msg_dict 返回 think_content/steps/think_seconds（agent 模式轨迹字段）。"""
    m = Message(
        id=uuid.uuid4(), conversation_id=uuid.uuid4(), role="assistant",
        content="分析完成", think_content="逐步分析", think_seconds=1.5,
        steps=[{"seq": 1, "action": "tool_call", "tool": "python_exec"}],
    )
    d = _msg_dict(m)
    assert d["think_content"] == "逐步分析"
    assert d["think_seconds"] == 1.5
    assert d["steps"] == [{"seq": 1, "action": "tool_call", "tool": "python_exec"}]


def test_msg_dict_think_and_steps_empty_for_legacy():
    """迁移前的历史消息无 think/steps/think_seconds → 返回空值，前端兼容。"""
    m = Message(id=uuid.uuid4(), conversation_id=uuid.uuid4(), role="assistant", content="hi")
    d = _msg_dict(m)
    assert d["think_content"] == ""
    assert d["think_seconds"] is None
    assert d["steps"] == []


# ── 消息稳定排序 ─────────────────────────────────────────


def test_msg_sort_key_stable():
    """seq 缺失（未赋序历史/直构消息）回退：时间正序；同刻 user 恒在 assistant 前。"""
    m0 = Message(
        id=uuid.UUID("00000000-0000-0000-0000-000000000000"),
        conversation_id=uuid.uuid4(), role="assistant", content="c", created_at=None,
    )
    m1 = Message(
        id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
        conversation_id=uuid.uuid4(), role="assistant", content="b",
        created_at=datetime(2026, 1, 1),
    )
    m2 = Message(
        id=uuid.UUID("00000000-0000-0000-0000-000000000002"),
        conversation_id=uuid.uuid4(), role="user", content="a",
        created_at=datetime(2026, 1, 1),
    )
    # m1/m2 同刻：m2(user) 依 role 序恒在 m1(assistant) 前，不由随机 id 决定
    assert sorted([m1, m2, m0], key=_msg_sort_key) == [m0, m2, m1]


def test_msg_sort_key_same_timestamp_pair_user_first():
    """回归：seq 缺失的兜底路径——同刻 pair 恒 user 在 assistant 前。

    旧实现同刻按随机 uuid id 兜底，约 50% 概率 AI 回复排到提问之前。此兜底路径
    （未赋序数据）由 role 层保证同刻 pair 内 user 恒先；真实新数据走 seq 主序
    （见 test_msg_sort_key_seq_dominant），不依赖该兜底。
    """
    ts = datetime(2026, 1, 2)
    conv = uuid.uuid4()
    for _ in range(20):
        a = Message(id=uuid.uuid4(), conversation_id=conv, role="user",
                    content="q", created_at=ts)
        b = Message(id=uuid.uuid4(), conversation_id=conv, role="assistant",
                    content="a", created_at=ts)
        assert [m.role for m in sorted([b, a], key=_msg_sort_key)] == \
            ["user", "assistant"]


def test_msg_sort_key_seq_dominant():
    """seq 主序：会话内单调递增即最终顺序，created_at 倒挂/同刻均不影响。"""
    ts1, ts2 = datetime(2026, 1, 2), datetime(2026, 1, 1)
    conv = uuid.uuid4()
    m1 = Message(id=uuid.uuid4(), conversation_id=conv, role="user", content="q1",
                 created_at=ts2, seq=1)
    m2 = Message(id=uuid.uuid4(), conversation_id=conv, role="assistant", content="a1",
                 created_at=ts1, seq=2)  # 回复时间戳更晚也须紧跟提问（同事务同刻退化）
    m3 = Message(id=uuid.uuid4(), conversation_id=conv, role="user", content="q2",
                 created_at=ts1, seq=3)
    m4 = Message(id=uuid.uuid4(), conversation_id=conv, role="assistant", content="a2",
                 created_at=ts1, seq=4)
    assert [m.content for m in sorted([m4, m1, m3, m2], key=_msg_sort_key)] == \
        ["q1", "a1", "q2", "a2"]


# ── 轨迹转换 + 持久化 ───────────────────────────────────


def test_agent_persist_payload_converts_trace():
    """trace → (think_content, steps)：think 并入思考文本，工具/产物归一为 AgentStep 形状。"""
    trace = [
        {"step": 1, "action": "plan", "detail": "启动"},
        {"step": 1, "action": "think", "detail": "先读取数据"},
        {"step": 1, "action": "tool_call", "tool": "file_read", "args": {"path": "data.csv"}},
        {"step": 1, "action": "tool_result", "tool": "file_read", "result": "a,b\n1,2"},
        {"step": 2, "action": "answer", "detail": "完成"},
    ]
    think, steps = _agent_persist_payload(trace, ["chart.png"], "/uploads/analysis/u1/abc")
    assert think == "先读取数据"
    assert steps == [
        {"seq": 1, "action": "tool_call", "tool": "file_read", "args": {"path": "data.csv"}},
        {"seq": 2, "action": "tool_result", "tool": "file_read", "result": "a,b\n1,2"},
        {"seq": 3, "action": "tool_result", "tool": "", "artifact": "chart.png",
         "url": "/uploads/analysis/u1/abc/chart.png"},
    ]


async def test_persist_writes_trace(_db):
    """agent 模式轨迹经 persist 写入：assistant 消息带 think_content/steps。"""
    user = User(username="tester", email="t@hipos.ai", hashed_password="x", code="USR-T")
    _db.add(user)
    await _db.flush()
    conv = Conversation(user_id=user.id, title="新对话")
    _db.add(conv)
    await _db.flush()

    await persist(
        _db, str(conv.id), user, "分析数据", "分析完成",
        think_content="正在读取数据…",
        steps=[{"seq": 1, "action": "tool_call", "tool": "python_exec", "args": {}}],
    )

    stmt = select(Message).where(Message.conversation_id == conv.id)
    rows = (await _db.execute(stmt)).scalars().all()
    assert len(rows) == 2
    ai = next(m for m in rows if m.role == "assistant")
    assert ai.content == "分析完成"
    assert ai.think_content == "正在读取数据…"
    assert ai.steps == [{"seq": 1, "action": "tool_call", "tool": "python_exec", "args": {}}]
    # seq 显式落定顺序：user 先、assistant 紧跟 +1（同事务 created_at 相同，顺序靠 seq）
    user_row = next(m for m in rows if m.role == "user")
    assert user_row.seq is not None
    assert ai.seq == user_row.seq + 1


# ── 质量归属（model/agent 列）────────────────────────────

async def test_add_message_pair_sets_ownership_on_ai_only(_db):
    """add_message_pair 传 model/agent → 仅 assistant 消息落值，user 消息恒 NULL。"""
    user = User(username="tester", email="t@hipos.ai", hashed_password="x", code="USR-T")
    _db.add(user)
    await _db.flush()
    conv = Conversation(user_id=user.id, title="新对话")
    _db.add(conv)
    await _db.flush()

    repo = ConversationRepository(_db)
    user_msg, ai_msg = await repo.add_message_pair(
        conv.id, "分析数据", "分析完成", model="deepseek-v4-flash", agent="analysis"
    )
    assert ai_msg.model == "deepseek-v4-flash"
    assert ai_msg.agent == "analysis"
    assert user_msg.model is None
    assert user_msg.agent is None


async def test_add_message_pair_stores_think_seconds_on_ai_only(_db):
    """add_message_pair 传 think_seconds → 仅 assistant 消息落值，user 消息恒 NULL。"""
    user = User(username="tester", email="t@hipos.ai", hashed_password="x", code="USR-T")
    _db.add(user)
    await _db.flush()
    conv = Conversation(user_id=user.id, title="新对话")
    _db.add(conv)
    await _db.flush()

    repo = ConversationRepository(_db)
    user_msg, ai_msg = await repo.add_message_pair(
        conv.id, "分析数据", "分析完成", think_seconds=1.5
    )
    assert ai_msg.think_seconds == 1.5
    assert user_msg.think_seconds is None


async def test_persist_passes_ownership_to_ai(_db):
    """persist 透传 model/agent 到 add_message_pair → 落库后 assistant 带归属、user 不带。"""
    user = User(username="tester", email="t@hipos.ai", hashed_password="x", code="USR-T")
    _db.add(user)
    await _db.flush()
    conv = Conversation(user_id=user.id, title="新对话")
    _db.add(conv)
    await _db.flush()

    await persist(_db, str(conv.id), user, "分析数据", "分析完成",
                  model="deepseek-v4-pro", agent="analysis")

    stmt = select(Message).where(Message.conversation_id == conv.id)
    rows = (await _db.execute(stmt)).scalars().all()
    ai = next(m for m in rows if m.role == "assistant")
    user_row = next(m for m in rows if m.role == "user")
    assert ai.model == "deepseek-v4-pro"
    assert ai.agent == "analysis"
    assert user_row.model is None and user_row.agent is None


async def test_persist_default_ownership_none_for_pure_llm(_db):
    """纯 LLM 路径不传 agent → assistant 有 model 无 agent（列空，前端归未知兜底）。"""
    user = User(username="tester", email="t@hipos.ai", hashed_password="x", code="USR-T")
    _db.add(user)
    await _db.flush()
    conv = Conversation(user_id=user.id, title="新对话")
    _db.add(conv)
    await _db.flush()

    await persist(_db, str(conv.id), user, "你好", "你好！", model="deepseek-v4-flash")

    stmt = select(Message).where(Message.conversation_id == conv.id)
    rows = (await _db.execute(stmt)).scalars().all()
    ai = next(m for m in rows if m.role == "assistant")
    assert ai.model == "deepseek-v4-flash"
    assert ai.agent is None
