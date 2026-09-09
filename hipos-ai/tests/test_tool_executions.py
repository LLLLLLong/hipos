"""工具级 today_calls 转真单测 —— tool_executions 写/读口径 + monitor 端点真实计数。

覆盖：log_tool_executions 批量写、count_tool_executions_by_tool 的 since/user 过滤、
ReActAgent._log_tool_call 埋点（无 tool_logging 跳过/写入/失败不阻断）、
tools-usage 端点把 catalog 与今日真实计数合并后按调用量倒序。
共享 hipos_test PG 库（drop_all+create_all 隔离），埋点路径 monkeypatch AsyncSessionLocal。
"""

import uuid
from datetime import timedelta

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.time_utils import utcnow
from src.crud.tool_execution_repository import (
    count_tool_executions_by_tool,
    log_tool_executions,
)
from src.infra.database import Base
from src.models.tool_execution import ToolExecution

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


async def _patched_inmemory(monkeypatch, db_url) -> async_sessionmaker:
    """共享测试库重建空表 + 把 AsyncSessionLocal 指到同库 sessionmaker 返回之。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", maker)
    return maker


# ── 写（log_tool_executions）+ 读（count_tool_executions_by_tool） ──


async def test_log_and_count_by_tool_with_filters(_db):
    """批量写按 tool_name 分组；since/user_id 过滤生效；无记录返回空 dict。"""
    uid_a, uid_b = uuid.uuid4(), uuid.uuid4()
    await log_tool_executions(_db, [
        {"tool_name": "calculator", "source": "chat", "user_id": uid_a},
        {"tool_name": "calculator", "source": "agent", "user_id": uid_b,
         "task_id": "t-1"},
        {"tool_name": "knowledge_search", "source": "workflow", "user_id": uid_a},
    ])
    assert await count_tool_executions_by_tool(_db) == {
        "calculator": 2, "knowledge_search": 1,
    }
    assert await count_tool_executions_by_tool(_db, user_id=uid_a) == {
        "calculator": 1, "knowledge_search": 1,
    }
    # since 过滤：所有行都晚于 1 天前；严格晚于 now → 0（now 取在插入之后，严格大于）
    since = utcnow() - timedelta(days=1)
    assert await count_tool_executions_by_tool(_db, since=since) == {
        "calculator": 2, "knowledge_search": 1,
    }
    assert await count_tool_executions_by_tool(_db, since=utcnow()) == {}
    assert await count_tool_executions_by_tool(_db, user_id=uuid.uuid4()) == {}


# ── ReActAgent._log_tool_call 埋点 ──────────────────────


async def test_log_tool_call_skips_when_no_tool_logging(monkeypatch):
    """未配 tool_logging（纯逻辑/测试）→ 零 DB 依赖直接返回。"""
    from src.agent.react_agent import ReActAgent

    # 若误走埋点会访问 AsyncSessionLocal → 用哨兵确保不被触碰
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", "SHOULD_NOT_BE_USED")
    agent = ReActAgent()  # tool_logging 缺省 None
    await agent._log_tool_call("calculator", None)  # 不抛、不连库


async def test_log_tool_call_writes_row(db_url, monkeypatch):
    """配 tool_logging（有 source/user）→ 工具激活落 1 条，含 task_id/source/user 归属。"""
    from src.agent.react_agent import ReActAgent

    maker = await _patched_inmemory(monkeypatch, db_url)

    uid = uuid.uuid4()
    agent = ReActAgent(tool_logging={"source": "agent", "user_id": uid})
    await agent._log_tool_call("calculator", "task-9")

    async with maker() as db:
        rows = (await db.execute(select(ToolExecution))).scalars().all()
    assert len(rows) == 1
    assert rows[0].tool_name == "calculator"
    assert rows[0].source == "agent"
    assert rows[0].task_id == "task-9"
    assert rows[0].user_id == uid


async def test_log_tool_call_swallows_db_error(db_url, monkeypatch):
    """埋点 DB 异常只告警不抛出（不影响 ReAct 循环 / 工具结果）。"""
    from src.agent.react_agent import ReActAgent

    await _patched_inmemory(monkeypatch, db_url)

    async def _boom(*_a, **_k):
        raise RuntimeError("db down")

    # 函数体内运行时 import → 打模块属性即生效；写入抛错必须被 _log_tool_call 吞掉
    monkeypatch.setattr(
        "src.crud.tool_execution_repository.log_tool_executions", _boom
    )
    agent = ReActAgent(tool_logging={"source": "agent"})
    await agent._log_tool_call("calculator", None)  # 捕获告警，不抛


# ── monitor tools-usage 端点转真 ────────────────────────


async def test_tools_usage_endpoint_returns_real_counts_sorted(_db):
    """今日有调用的工具置首且计数真实；catalog 中零调用项仍返回（供前端柱状图补零）。"""
    from src.agent.tools import _ANALYSIS_TOOLS, _BUILTIN_TOOLS
    from src.api.v1.agent_monitor_api import agent_tools_usage

    catalog = [t.name for t in (*_BUILTIN_TOOLS, *_ANALYSIS_TOOLS)]
    assert "calculator" in catalog

    uid = uuid.uuid4()
    await log_tool_executions(_db, [
        {"tool_name": "calculator", "source": "agent", "user_id": uid},
        {"tool_name": "calculator", "source": "chat", "user_id": uid},
        {"tool_name": "file_read", "source": "workflow", "user_id": uid},
    ])

    items = await agent_tools_usage(db=_db, _user=None)
    names = [t["name"] for t in items]
    calls = [t["today_calls"] for t in items]
    assert calls == sorted(calls, reverse=True)  # 前端柱宽基准=首项，倒序
    by_name = {t["name"]: t for t in items}
    # 全 catalog 在列（含零调用），计数与 seed 一致
    assert set(names) == set(catalog)
    assert by_name["calculator"]["today_calls"] == 2
    assert by_name["file_read"]["today_calls"] == 1
    assert by_name["knowledge_search"]["today_calls"] == 0
    assert names[0] == "calculator"  # 最大调用量排首（前端柱宽基准）
