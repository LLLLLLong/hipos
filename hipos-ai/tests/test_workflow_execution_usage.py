"""workflow 独立用量记账单测 —— usage 归属/聚合口径 + 执行记录成本写回。

覆盖：log_usage 携带 workflow_execution_id 落列、get_workflow_execution_usage 只聚合
成功调用（失败行排除）、record_execution 按预生成 execution_id 聚合写回 cost/tokens。
共享 hipos_test PG 库（drop_all+create_all 隔离），record_execution 走独立会话
monkeypatch AsyncSessionLocal。
"""

import uuid

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.token_tracker import (
    FINISH_ERROR,
    get_workflow_execution_usage,
    log_usage,
)
from src.infra.database import Base
from src.models.token_usage import TokenUsage
from src.models.workflow import Workflow
from src.models.workflow_execution import WorkflowExecution
from src.services.workflow_runtime_service import record_execution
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


async def _patched_inmemory(monkeypatch, db_url) -> async_sessionmaker:
    """共享测试库重建空表 + 把 record_execution 用的 AsyncSessionLocal 指到同库返回之。

    注意：workflow_runtime_service 在模块顶层绑定 AsyncSessionLocal，monkeypatch 必须
    打该 service 模块属性（而非仅 infra.database），否则多测试共用已缓存绑定会串库。
    """
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(
        "src.services.workflow_runtime_service.AsyncSessionLocal", maker
    )
    return maker


# ── usage 写列 + 聚合读（get_workflow_execution_usage） ──


async def test_log_usage_attributes_and_aggregates_success_only(_db):
    """workflow_execution_id 落列；聚合只算成功行，失败行/他执行不掺入。"""
    exec_id, other_id = uuid.uuid4(), uuid.uuid4()
    uid = await add_user(_db)  # token_usage.user_id FK → users 父行

    await log_usage(_db, user_id=uid, model="deepseek-v4-flash",
                    endpoint="/workflow/run/w1", workflow_execution_id=exec_id,
                    prompt_tokens=300, completion_tokens=200, total_tokens=500, cost=0.5)
    await log_usage(_db, user_id=uid, model="deepseek-v4-flash",
                    endpoint="/workflow/run/w1", workflow_execution_id=exec_id,
                    prompt_tokens=100, completion_tokens=200, total_tokens=300, cost=0.3)
    # 失败行：显式 error → 不累计成本/token（防失败行携带成本流入执行成本）
    await log_usage(_db, user_id=uid, model="deepseek-v4-flash",
                    endpoint="/workflow/run/w1", workflow_execution_id=exec_id,
                    prompt_tokens=200, completion_tokens=0, total_tokens=200, cost=0.2,
                    finish_status=FINISH_ERROR, error_type="timeout")
    # 其它执行归属：不掺入本执行聚合
    await log_usage(_db, user_id=uid, model="deepseek-v4-flash",
                    endpoint="/workflow/run/w2", workflow_execution_id=other_id,
                    prompt_tokens=900, completion_tokens=100, total_tokens=1000, cost=9.0)

    assert await get_workflow_execution_usage(_db, exec_id) == {
        "calls": 2, "total_tokens": 800, "cost": 0.8,
    }
    # 历史成功行 finish_status=NULL 也按成功计（与用量聚合口径一致）
    rows = (await _db.execute(select(TokenUsage))).scalars().all()
    assert len(rows) == 4
    assert all(r.workflow_execution_id == exec_id for r in rows[:3])


async def test_workflow_execution_usage_empty_for_unknown(_db):
    """无归属记录的执行 → 全 0（不抛）。"""
    assert await get_workflow_execution_usage(_db, uuid.uuid4()) == {
        "calls": 0, "total_tokens": 0, "cost": 0.0,
    }


# ── record_execution 写回（cost/total_tokens 聚合落列） ──


async def test_record_execution_writeback_usage(db_url, monkeypatch):
    """带 execution_id 落执行 → 按 id 聚合成功 usage 写回 total_tokens/cost。"""
    maker = await _patched_inmemory(monkeypatch, db_url)

    exec_id, wf_id = uuid.uuid4(), uuid.uuid4()
    # 预置 usage：2 成功 + 1 失败（失败行不累计）
    async with maker() as seed:
        uid = await add_user(seed)  # 父行：users + work_flows（execution/usage 外键指向）
        seed.add(Workflow(id=wf_id, name="wf", status="active", is_active=True))
        await seed.commit()
        await log_usage(seed, user_id=uid, model="deepseek-v4-flash",
                        endpoint=f"/workflow/run/{wf_id}", workflow_execution_id=exec_id,
                        prompt_tokens=500, completion_tokens=500, total_tokens=1000, cost=1.0)
        await log_usage(seed, user_id=uid, model="deepseek-v4-flash",
                        endpoint=f"/workflow/run/{wf_id}", workflow_execution_id=exec_id,
                        prompt_tokens=100, completion_tokens=200, total_tokens=300, cost=0.3)
        await log_usage(seed, user_id=uid, model="deepseek-v4-flash",
                        endpoint=f"/workflow/run/{wf_id}", workflow_execution_id=exec_id,
                        prompt_tokens=200, completion_tokens=0, total_tokens=200, cost=0.2,
                        finish_status=FINISH_ERROR, error_type="provider_error")
        await seed.commit()

    await record_execution(
        workflow_id=wf_id, user_id=uid, source_type="manual", status="success",
        inputs={}, output="ok", steps=[], duration_ms=120, error=None,
        execution_id=exec_id,
    )

    async with maker() as db:
        row = (await db.execute(
            select(WorkflowExecution).where(WorkflowExecution.id == exec_id)
        )).scalar_one()
        # 成功 usage 写回：1.0 + 0.3 cost，1000 + 300 tokens；失败行 0.2/200 不掺入
        assert row.total_tokens == 1300
        assert round(float(row.cost_estimate or 0.0), 6) == 1.3
        assert row.status == "success"


async def test_record_execution_without_execution_id_keeps_zero(db_url, monkeypatch):
    """无 execution_id（缺省路径，不显式传 PK）→ ORM 默认生成 id，cost 保持 0。"""
    maker = await _patched_inmemory(monkeypatch, db_url)

    wf_id = uuid.uuid4()
    async with maker() as seed:
        uid = await add_user(seed)  # 父行：users + work_flows（execution 外键指向）
        seed.add(Workflow(id=wf_id, name="wf", status="active", is_active=True))
        await seed.commit()
    await record_execution(
        workflow_id=wf_id, user_id=uid, source_type="schedule", status="success",
        inputs={}, output="ok", steps=[], duration_ms=10, error=None,
    )

    async with maker() as db:
        row = (await db.execute(select(WorkflowExecution))).scalar_one()
        assert row.id is not None  # PK 默认 uuid4，未被显式 None 覆盖
        assert row.total_tokens == 0
        assert float(row.cost_estimate or 0.0) == 0.0
