"""awaiting 人工断点（HITL）测试。

覆盖：主拓扑挂起返回 checkpoint / approve 注入续跑成功且 steps 连续 / reject 中止 /
循环与并行容器内 awaiting 报错 / 并发多断点报错 / resume 服务层校验（409 非挂起、403
归属）/ checkpoint 恢复语义（多断点链式续跑）。执行器侧纯函数无 DB；resume 服务层用
共享 hipos_test PG 库（monkeypatch 运行时服务 AsyncSessionLocal，与 usage 测试同法）。
"""

import types
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.agent.workflow_executor import execute_workflow
from src.infra.database import Base
from src.models.workflow import Workflow
from src.models.workflow_execution import WorkflowExecution
from src.services.workflow_runtime_service import (
    WorkflowResumeError,
    record_execution,
    resume_execution,
)
from tests._db import add_user


def _awaiting_flow(ref: str = "approval") -> dict:
    """审批断点流程：start → await(人工审批) → after(code 读 ref) → end。"""
    return {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {
                "id": "await",
                "data": {
                    "nodeType": "awaiting",
                    "mode": "approval",
                    "prompt": "请审批这笔工单",
                    "ref": ref,
                    "outputs": [{"name": ref, "type": "string"}],
                    "label": "审批",
                },
            },
            {
                "id": "after",
                "data": {
                    "nodeType": "code",
                    "code": f'result = context.get("{ref}", "NO_VAL")',
                    "output_key": "r",
                },
            },
            {"id": "end", "data": {"nodeType": "end", "output_key": "r"}},
        ],
        "edges": [
            {"source": "start", "target": "await"},
            {"source": "await", "target": "after"},
            {"source": "after", "target": "end"},
        ],
    }


def _seed(checkpoint: dict, decision: str, inputs: dict | None = None) -> dict:
    """把 checkpoint 扩为续跑种子（decision/inputs 为当次人工决策，不落库）。"""
    return {**checkpoint, "decision": decision, "inputs": inputs or {}}


# ── 执行器侧：挂起 / 续跑 / 中止 / 容器不支持 / 恢复语义 ─────────────


@pytest.mark.asyncio
async def test_topology_awaiting_pauses_with_checkpoint():
    """执行到 awaiting 停止推进下游，返回 status/awaiting_node/checkpoint。"""
    result = await execute_workflow(_awaiting_flow())
    assert result["status"] == "awaiting"
    node = result["awaiting_node"]
    assert node["node_id"] == "await"
    assert node["mode"] == "approval"
    assert node["prompt"] == "请审批这笔工单"
    assert node["ref"] == "approval"
    # 挂起：下游 after/end 未执行
    assert [s["node_id"] for s in result["steps"]] == ["start", "await"]
    assert "after" not in [s["node_id"] for s in result["steps"]]
    # checkpoint 现场齐备：context/visited/steps/indegree/pending
    ckpt = result["checkpoint"]
    assert ckpt["pending"]["node_id"] == "await"
    visited = set(ckpt["visited"])
    assert visited == {"await", "start"}
    assert ckpt["indegree"]["after"] == 1  # await 出边尚未 decrement
    # 挂起步骤本身状态 awaiting
    await_step = next(s for s in result["steps"] if s["node_id"] == "await")
    assert await_step["status"] == "awaiting"


@pytest.mark.asyncio
async def test_resume_approve_injects_and_steps_continuous():
    """approve 注入人工值续跑：终态成功、steps 连续无断点重复、下游读到注入值。"""
    flow = _awaiting_flow()
    first = await execute_workflow(flow)
    result = await execute_workflow(
        flow, seed=_seed(first["checkpoint"], "approve", {"approval": "同意"})
    )
    assert result.get("error") is None
    assert result["output"] == "同意"
    ids = [s["node_id"] for s in result["steps"]]
    assert ids == ["start", "await", "after", "end"]
    # awaiting 节点只出现一次（续跑复用现场，不重复挂起）
    assert ids.count("await") == 1
    await_step = next(s for s in result["steps"] if s["node_id"] == "await")
    assert await_step["status"] == "awaiting"
    assert await_step["decision"]["decision"] == "approve"
    assert await_step["decision"]["inputs"] == {"approval": "同意"}
    after_step = next(s for s in result["steps"] if s["node_id"] == "after")
    assert after_step["result"] == "同意"


@pytest.mark.asyncio
async def test_resume_approval_default_value():
    """approval 模式未传输入 → ref 默认写 approved，下游可取。"""
    flow = _awaiting_flow()
    first = await execute_workflow(flow)
    result = await execute_workflow(flow, seed=_seed(first["checkpoint"], "approve", {}))
    assert result["output"] == "approved"
    assert result.get("error") is None


@pytest.mark.asyncio
async def test_resume_reject_aborts():
    """reject 中止流程：返回 error 终态文案，下游不执行。"""
    flow = _awaiting_flow()
    first = await execute_workflow(flow)
    result = await execute_workflow(flow, seed=_seed(first["checkpoint"], "reject"))
    assert result.get("error") == "人工审批已拒绝，流程中止"
    ids = [s["node_id"] for s in result["steps"]]
    assert "after" not in ids
    await_step = next(s for s in result["steps"] if s["node_id"] == "await")
    assert await_step["decision"]["decision"] == "reject"


def _loop_awaiting_flow() -> dict:
    """循环容器 + 子 awaiting（后端不支持，应报固定文案）。"""
    return {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {
                "id": "loop1",
                "data": {"nodeType": "loop", "mode": "count", "count": 1, "max_iterations": 5},
            },
            {
                "id": "child",
                "data": {"nodeType": "awaiting", "mode": "approval", "prompt": "x", "ref": "r"},
                "parentId": "loop1",
            },
            {"id": "end", "data": {"nodeType": "end"}},
        ],
        "edges": [
            {"source": "start", "target": "loop1"},
            {"source": "loop1", "target": "end"},
        ],
    }


def _parallel_awaiting_flow() -> dict:
    """并行容器 + 子 awaiting（后端不支持，应报固定文案）。"""
    return {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {"id": "par", "data": {"nodeType": "parallel", "output_key": "pr"}},
            {
                "id": "child",
                "data": {"nodeType": "awaiting", "mode": "approval", "prompt": "x", "ref": "r"},
                "parentId": "par",
            },
            {"id": "end", "data": {"nodeType": "end"}},
        ],
        "edges": [
            {"source": "start", "target": "par"},
            {"source": "par", "target": "end"},
        ],
    }


@pytest.mark.asyncio
async def test_awaiting_in_loop_container_errors():
    """循环容器内的 awaiting：不支持，中断返回固定文案。"""
    result = await execute_workflow(_loop_awaiting_flow())
    assert "暂不支持" in (result.get("error") or "")
    assert "容器内" in (result.get("error") or "")


@pytest.mark.asyncio
async def test_awaiting_in_parallel_container_errors():
    """并行容器内的 awaiting：不支持，中断返回固定文案。"""
    result = await execute_workflow(_parallel_awaiting_flow())
    assert "暂不支持" in (result.get("error") or "")
    assert "容器内" in (result.get("error") or "")


@pytest.mark.asyncio
async def test_multi_awaiting_same_batch_errors():
    """同一批次出现多个断点：并行挂起暂不支持，报错而非静默只挂一个。"""
    flow = {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {
                "id": "a",
                "data": {"nodeType": "awaiting", "mode": "approval", "prompt": "x", "ref": "r1"},
            },
            {
                "id": "b",
                "data": {"nodeType": "awaiting", "mode": "approval", "prompt": "y", "ref": "r2"},
            },
            {"id": "end", "data": {"nodeType": "end"}},
        ],
        "edges": [
            {"source": "start", "target": "a"},
            {"source": "start", "target": "b"},
        ],
    }
    result = await execute_workflow(flow)
    assert "多个人工审批节点" in (result.get("error") or "")


def _chained_awaiting_flow() -> dict:
    """两道连续断点流程：await1 → m1 → await2 → m2。"""
    return {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {
                "id": "await1",
                "data": {
                    "nodeType": "awaiting",
                    "mode": "approval",
                    "prompt": "第一道",
                    "ref": "r1",
                },
            },
            {
                "id": "m1",
                "data": {
                    "nodeType": "code",
                    "code": 'result = context.get("r1", "") + "_1"',
                    "output_key": "r1",
                },
            },
            {
                "id": "await2",
                "data": {
                    "nodeType": "awaiting",
                    "mode": "approval",
                    "prompt": "第二道",
                    "ref": "r2",
                },
            },
            {
                "id": "m2",
                "data": {
                    "nodeType": "code",
                    "code": 'result = context.get("r2", "") + "_2"',
                    "output_key": "r2",
                },
            },
            {"id": "end", "data": {"nodeType": "end", "output_key": "r2"}},
        ],
        "edges": [
            {"source": "start", "target": "await1"},
            {"source": "await1", "target": "m1"},
            {"source": "m1", "target": "await2"},
            {"source": "await2", "target": "m2"},
            {"source": "m2", "target": "end"},
        ],
    }


@pytest.mark.asyncio
async def test_chained_awaiting_resume_semantics():
    """多断点链式续跑：第一次 approve 后再次挂起换新 checkpoint，第二次续跑收敛终态。"""
    flow = _chained_awaiting_flow()
    first = await execute_workflow(flow)
    assert first["status"] == "awaiting"
    assert first["awaiting_node"]["node_id"] == "await1"
    second = await execute_workflow(
        flow, seed=_seed(first["checkpoint"], "approve", {"r1": "A"})
    )
    # 续跑再遇断点：挂起 await2，现场含新 checkpoint
    assert second["status"] == "awaiting"
    assert second["awaiting_node"]["node_id"] == "await2"
    assert [s["node_id"] for s in second["steps"]].count("await1") == 1
    third = await execute_workflow(
        flow, seed=_seed(second["checkpoint"], "approve", {"r2": "B"})
    )
    assert third.get("error") is None
    assert third["output"] == "B_2"
    ids = [s["node_id"] for s in third["steps"]]
    assert ids == ["start", "await1", "m1", "await2", "m2", "end"]


# ── resume 服务层：校验 / 落库回写（共享 PG 测试库） ─────────────


@pytest_asyncio.fixture
async def _maker(db_url, monkeypatch):
    """共享测试库 maker：重建空表 + 把运行时服务 AsyncSessionLocal 指到同库。

    monkeypatch 打 service 模块属性（非 infra.database）防缓存绑定串库；
    共享 PG 库——测试/服务各开短会话读写同一库，任何时刻不并发持有
    两个会话（record/resume 内部自开自关，与 usage 测试同法）。
    """
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr("src.services.workflow_runtime_service.AsyncSessionLocal", maker)
    yield maker
    await engine.dispose()


async def _seed_execution_row(
    db,
    *,
    status: str,
    resume_state: dict | None,
    pending_info: dict | None,
    user_id,
    wf_id,
) -> uuid.UUID:
    """直接插一条执行记录（service 校验/回写用）。"""
    exe_id = uuid.uuid4()
    db.add(
        WorkflowExecution(
            id=exe_id, workflow_id=wf_id, user_id=user_id, status=status,
            inputs={}, output="", steps=[], duration_ms=10, error=None,
            resume_state=resume_state, pending_info=pending_info,
        )
    )
    await db.commit()
    return exe_id


async def _resume_user(uid: uuid.UUID, admin: bool = False):
    """轻量操作者对象（resume_execution 只读 id/roles）。"""
    roles = [types.SimpleNamespace(name="admin")] if admin else []
    return types.SimpleNamespace(id=uid, roles=roles)


async def _seed_workflow(db, wf_id: uuid.UUID, flow: dict) -> None:
    """插入 active 流程行（resume 服务层先校验流程存在/定义）。"""
    db.add(Workflow(id=wf_id, name="审批流", status="active", flow_definition=flow))
    await db.commit()


@pytest.mark.asyncio
async def test_resume_validation_non_awaiting_409(_maker):
    """非 awaiting 态执行 → 409。"""
    async with _maker() as db:
        uid = await add_user(db)  # workflow_executions.user_id FK → users 父行
        wf_id = uuid.uuid4()
        await db.commit()
        await _seed_workflow(db, wf_id, _awaiting_flow())
        exe_id = await _seed_execution_row(
            db,
            status="success",
            resume_state=None,
            pending_info=None,
            user_id=uid,
            wf_id=wf_id,
        )
    with pytest.raises(WorkflowResumeError) as ei:
        await resume_execution(
            execution_id=exe_id, user=await _resume_user(uid), decision="approve"
        )
    assert ei.value.status_code == 409


@pytest.mark.asyncio
async def test_resume_validation_ownership_403(_maker):
    """非本人非 admin → 403。"""
    async with _maker() as db:
        uid = await add_user(db)  # 执行行 user_id 归属真人；other 仅作"他人"操作者
        wf_id, other = uuid.uuid4(), uuid.uuid4()
        await db.commit()
        await _seed_workflow(db, wf_id, _awaiting_flow())
        exe_id = await _seed_execution_row(
            db,
            status="awaiting",
            resume_state={"pending": {"node_id": "await"}},
            pending_info={"node_id": "await"},
            user_id=uid,
            wf_id=wf_id,
        )
    with pytest.raises(WorkflowResumeError) as ei:
        await resume_execution(
            execution_id=exe_id, user=await _resume_user(other), decision="approve"
        )
    assert ei.value.status_code == 403


@pytest.mark.asyncio
async def test_resume_full_flow_approve_writeback(_maker):
    """挂起落库 → admin approve 续跑 → 同一执行行回写终态 + 完整 steps + 现场清空。"""
    wf_id, exe_id = uuid.uuid4(), uuid.uuid4()
    flow = _awaiting_flow()
    async with _maker() as db:
        uid = await add_user(db)  # 执行行 user_id FK → users 父行
        await db.commit()
        await _seed_workflow(db, wf_id, flow)

    first = await execute_workflow(
        flow,
        inputs={},
        usage_ctx={"endpoint": f"/workflow/run/{wf_id}", "user_id": uid},
        workflow_execution_id=exe_id,
        workflow_id=wf_id,
    )
    assert first["status"] == "awaiting"
    await record_execution(
        workflow_id=wf_id, user_id=uid, source_type="manual", status="awaiting",
        inputs={}, output="", steps=first["steps"], duration_ms=10, error=None,
        execution_id=exe_id,
        resume_state=first["checkpoint"], pending_info=first["awaiting_node"],
    )

    result = await resume_execution(
        execution_id=exe_id,
        user=await _resume_user(uid, admin=True),
        decision="approve",
        inputs={"approval": "批准"},
    )
    assert result.get("error") is None
    assert result["output"] == "批准"

    async with _maker() as db:
        row = (
            await db.execute(
                select(WorkflowExecution).where(WorkflowExecution.id == exe_id)
            )
        ).scalar_one()
        assert row.status == "success"
        assert row.resume_state is None  # 终态清空断点现场
        assert row.pending_info is None
        assert [s["node_id"] for s in row.steps] == ["start", "await", "after", "end"]
        assert row.id == exe_id  # 同一条执行行，历史不分裂


@pytest.mark.asyncio
async def test_resume_full_flow_reject_error_writeback(_maker):
    """reject → 同一执行行回写 error 终态（错误文案固定）。"""
    wf_id, exe_id = uuid.uuid4(), uuid.uuid4()
    flow = _awaiting_flow()
    async with _maker() as db:
        uid = await add_user(db)  # 执行行 user_id FK → users 父行
        await db.commit()
        await _seed_workflow(db, wf_id, flow)

    first = await execute_workflow(
        flow, workflow_execution_id=exe_id, workflow_id=wf_id
    )
    await record_execution(
        workflow_id=wf_id, user_id=uid, source_type="manual", status="awaiting",
        inputs={}, output="", steps=first["steps"], duration_ms=10, error=None,
        execution_id=exe_id,
        resume_state=first["checkpoint"], pending_info=first["awaiting_node"],
    )

    result = await resume_execution(
        execution_id=exe_id,
        user=await _resume_user(uid, admin=True),
        decision="reject",
    )
    assert result.get("error") == "人工审批已拒绝，流程中止"
    async with _maker() as db:
        row = (
            await db.execute(
                select(WorkflowExecution).where(WorkflowExecution.id == exe_id)
            )
        ).scalar_one()
        assert row.status == "error"
        assert row.resume_state is None
