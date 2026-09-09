"""运行时审批（HITL 挂起）测试。

连接器动作授权闸在值守流程（usage_ctx.hitl=True）下无授权时不再立即拒绝，而是转
status=awaiting + kind=connector_action 挂起；无人值守面（不带 hitl）保持立即拒绝。
resume approve 由 service 层先 upsert grant 再续跑重跑该节点放行真实外呼；reject 落
denied 记录后中止。共享 hipos_test PG 库 + mock httpx.AsyncClient 不真实外呼。

覆盖：
- manual（hitl）write 动作无 grant → 挂起 awaiting(kind=connector_action)，无 denied 落库/外呼
- 对照：无 hitl 无人值守 → 闸立即拒绝（不外呼、落 denied）——run_and_record 面零回归
- resume approve 全链：settle upsert grant + 续跑重跑闸放行 → 真实外呼一次、grant/call 落库
- resume reject 全链：settle 落 denied + 中止，无外呼
"""

import types
import uuid

import httpx
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.agent.workflow_executor import execute_workflow
from src.infra.database import Base
from src.models.connector import Connector, ConnectorAction, ConnectorActionGrant, ConnectorCall
from src.models.workflow import Workflow
from src.models.workflow_execution import WorkflowExecution
from src.services.workflow_runtime_service import resume_execution
from tests._db import add_user

# 公网 IP 字面量：过 _validate_url 的 SSRF 白名单（外呼被 mock，不真实发送）
_BASE = "http://93.184.216.34"
_OK_TEXT = '{"ok": true}'


class _FakeResponse:
    """伪响应：固定文本/状态/content-type。"""

    def __init__(self) -> None:
        self.text = _OK_TEXT
        self.status_code = 200
        self.headers = {"content-type": "application/json"}


class _FakeClient:
    """伪 httpx.AsyncClient：返回预设响应（不真实网络调用）。"""

    def __init__(self, *_: object, **__: object) -> None:
        self.resp = _FakeResponse()

    async def __aenter__(self) -> "_FakeClient":
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    async def request(self, *_: object, **__: object) -> _FakeResponse:
        return self.resp


def _patch(monkeypatch, maker, called: list) -> None:
    """把执行器/服务的 AsyncSessionLocal 指到测试库 + mock 外呼（called 记次数）。"""
    # exec_connector 函数内延迟 import infra 源；service 顶层绑定 → 两处都须指同库
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", maker)
    monkeypatch.setattr("src.services.workflow_runtime_service.AsyncSessionLocal", maker)

    def _factory(*_: object, **__: object) -> _FakeClient:
        called.append(1)
        return _FakeClient()

    monkeypatch.setattr(httpx, "AsyncClient", _factory)


@pytest_asyncio.fixture
async def _maker(db_url, monkeypatch):
    """共享测试库重建空表，AsyncSessionLocal 指向同库，返回可写 sessionmaker。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    _patch(monkeypatch, maker, [])
    yield maker
    await engine.dispose()


def _workflow_row(flow: dict | None = None) -> Workflow:
    """构造已启用流程行（grant/connector_call 的 workflow 外键指向；resume 需真实定义）。"""
    return Workflow(
        id=uuid.uuid4(),
        code=f"WF-{uuid.uuid4().hex[:6].upper()}",
        name=f"wf-{uuid.uuid4().hex[:6]}",
        status="active",
        is_active=True,
        flow_definition=flow or {"nodes": []},
    )


def _connector_row() -> Connector:
    """构造连接器行（rest 类型，公网地址）。"""
    return Connector(
        id=uuid.uuid4(),
        code=f"conn-{uuid.uuid4().hex[:6]}",
        name=f"连接器-{uuid.uuid4().hex[:6]}",
        base_url=_BASE,
        type="rest",
        auth_type="none",
        field_map={},
        is_active=True,
    )


def _action_row(connector_id: uuid.UUID, *, danger: str = "write") -> ConnectorAction:
    """构造动作（默认 write 分级）。"""
    return ConnectorAction(
        id=uuid.uuid4(),
        connector_id=connector_id,
        code=f"act-{uuid.uuid4().hex[:6]}",
        name="act",
        method="POST",
        path="/v1/things",
        params_schema=[],
        danger=danger,
        idempotent=False,
        output_fields=None,
        is_active=True,
    )


def _action_flow(connector_id: uuid.UUID, action_id: uuid.UUID) -> dict:
    """动作流程：start → conn(动作外呼) → end。"""
    return {
        "nodes": [
            {"id": "start", "data": {"nodeType": "start", "inputs": []}},
            {
                "id": "conn",
                "data": {
                    "nodeType": "connector",
                    "connector_id": str(connector_id),
                    "action_id": str(action_id),
                    "async_mode": False,
                    "params": [],
                    "truncate_limit": 2000,
                },
            },
            {"id": "end", "data": {"nodeType": "end", "output_key": ""}},
        ],
        "edges": [
            {"source": "start", "target": "conn"},
            {"source": "conn", "target": "end"},
        ],
    }


async def _seed_rows(maker, rows: list) -> None:
    """把构造好的模型行写入测试库。"""
    async with maker() as db:
        db.add_all(rows)
        await db.commit()


async def _manual_run(flow: dict, wf_id: uuid.UUID, uid: uuid.UUID, exe_id: uuid.UUID) -> dict:
    """值守（hitl）手动运行流程：usage_ctx 带 hitl=True。"""
    return await execute_workflow(
        flow,
        inputs={},
        usage_ctx={"endpoint": f"/workflow/run/{wf_id}", "user_id": uid, "hitl": True},
        workflow_execution_id=exe_id,
        workflow_id=wf_id,
    )


async def _grant_rows(maker) -> list[ConnectorActionGrant]:
    """读库内全部授权行。"""
    async with maker() as db:
        return list((await db.execute(select(ConnectorActionGrant))).scalars().all())


async def _calls(maker) -> list[ConnectorCall]:
    """读库内全部调用记录。"""
    async with maker() as db:
        return list((await db.execute(select(ConnectorCall))).scalars().all())


async def _operator(uid: uuid.UUID, admin: bool = True):
    """轻量操作者对象（resume_execution 只读 id/roles）。"""
    roles = [types.SimpleNamespace(name="admin")] if admin else []
    return types.SimpleNamespace(id=uid, roles=roles)


async def _await_execution_row(
    maker,
    *,
    wf_id: uuid.UUID,
    uid: uuid.UUID,
    exe_id: uuid.UUID,
    resume_state: dict,
    pending_info: dict,
) -> None:
    """把挂起执行落 awaiting 行（service 校验/回写对象）。"""
    async with maker() as db:
        db.add(
            WorkflowExecution(
                id=exe_id, workflow_id=wf_id, user_id=uid, status="awaiting",
                inputs={}, output="", steps=[], duration_ms=5, error=None,
                resume_state=resume_state, pending_info=pending_info,
            )
        )
        await db.commit()


# ── 值守挂起分流 / 无人值守对照 ───────────────────────────────


async def test_hitl_write_without_grant_pauses(monkeypatch, _maker):
    """值守（hitl）write 动作无 grant → 挂起 awaiting(kind=connector_action)，不外呼/落 denied。"""
    wf, conn = _workflow_row(), _connector_row()
    action = _action_row(conn.id)
    await _seed_rows(_maker, [wf, conn, action])
    called: list[int] = []
    _patch(monkeypatch, _maker, called)
    exe_id = uuid.uuid4()

    result = await _manual_run(_action_flow(conn.id, action.id), wf.id, uuid.uuid4(), exe_id)

    assert called == []  # 未产生任何外呼
    assert result["status"] == "awaiting"
    node = result["awaiting_node"]
    assert node["kind"] == "connector_action"
    assert node["action_code"] == action.code
    assert node["danger"] == "write"
    assert node["connector_id"] == str(conn.id)
    # 挂起 step 留在 steps 时间线；checkpoint pending 携带 kind 供续跑分流
    assert any(s.get("status") == "awaiting" for s in result["steps"])
    assert result["checkpoint"]["pending"]["kind"] == "connector_action"
    assert await _calls(_maker) == []  # 不落 denied


async def test_unattended_write_without_grant_still_denied(monkeypatch, _maker):
    """对照：无人值守（无 hitl）write 无 grant → 闸立即拒绝（落 denied，不外呼）零回归。"""
    wf, conn = _workflow_row(), _connector_row()
    action = _action_row(conn.id)
    await _seed_rows(_maker, [wf, conn, action])
    called: list[int] = []
    _patch(monkeypatch, _maker, called)
    exe_id = uuid.uuid4()
    async with _maker() as db:
        owner = await add_user(db)  # 执行落库 user_id FK → users 父行
        await db.commit()

    result = await execute_workflow(
        _action_flow(conn.id, action.id),
        inputs={},
        usage_ctx={"endpoint": f"/workflow/run/{wf.id}", "user_id": owner},
        workflow_execution_id=exe_id,
        workflow_id=wf.id,
    )

    assert called == []
    assert result.get("status") != "awaiting"  # 流程不被挂起，denied step 照常推进下游
    denied = [s for s in result["steps"] if s.get("status") == "denied"]
    assert denied and "未获流程授权" in denied[0]["result"]
    calls = await _calls(_maker)
    assert len(calls) == 1 and calls[0].status == "denied"


# ── resume 分流：approve 补授权放行 / reject 落拒绝中止 ─────────────


async def test_resume_approve_grants_and_runs_outbound(monkeypatch, _maker):
    """approve 全链：settle upsert grant → 续跑重跑动作节点闸放行 → 真实外呼一次。"""
    conn = _connector_row()
    action = _action_row(conn.id)
    flow = _action_flow(conn.id, action.id)
    wf = _workflow_row(flow)
    await _seed_rows(_maker, [wf, conn, action])
    called: list[int] = []
    _patch(monkeypatch, _maker, called)
    exe_id = uuid.uuid4()
    async with _maker() as db:
        uid = await add_user(db)  # 挂起执行行 user_id FK → users 父行
        await db.commit()

    first = await _manual_run(_action_flow(conn.id, action.id), wf.id, uid, exe_id)
    assert first["status"] == "awaiting"
    await _await_execution_row(
        _maker,
        wf_id=wf.id,
        uid=uid,
        exe_id=exe_id,
        resume_state=first["checkpoint"],
        pending_info=first["awaiting_node"],
    )

    result = await resume_execution(
        execution_id=exe_id, user=await _operator(uid), decision="approve", inputs={}
    )

    assert result.get("error") is None
    assert called == [1]  # 仅续跑重跑放行的那一次真实外呼
    # settle 已为流程落 (workflow, connector, action) 授权
    grants = await _grant_rows(_maker)
    assert len(grants) == 1
    assert grants[0].max_danger == "write"
    # 外呼成功记录落库
    calls = await _calls(_maker)
    assert len(calls) == 1 and calls[0].status == "success"
    assert any(s.get("status") == "ok" for s in result["steps"])
    # 原挂起 step 保留时间线并标记已通过（供前端显示 ✓，非未决 ⏳）
    await_steps = [s for s in result["steps"] if s.get("status") == "awaiting"]
    assert len(await_steps) == 1
    assert await_steps[0].get("decision", {}).get("decision") == "approve"


async def test_resume_reject_records_denied_and_aborts(monkeypatch, _maker):
    """reject 全链：settle 落 denied 调用 + 中止（无外呼）。"""
    conn = _connector_row()
    action = _action_row(conn.id)
    flow = _action_flow(conn.id, action.id)
    wf = _workflow_row(flow)
    await _seed_rows(_maker, [wf, conn, action])
    called: list[int] = []
    _patch(monkeypatch, _maker, called)
    exe_id = uuid.uuid4()
    async with _maker() as db:
        uid = await add_user(db)  # 挂起执行行 user_id FK → users 父行
        await db.commit()

    first = await _manual_run(_action_flow(conn.id, action.id), wf.id, uid, exe_id)
    assert first["status"] == "awaiting"
    await _await_execution_row(
        _maker,
        wf_id=wf.id,
        uid=uid,
        exe_id=exe_id,
        resume_state=first["checkpoint"],
        pending_info=first["awaiting_node"],
    )

    result = await resume_execution(
        execution_id=exe_id, user=await _operator(uid), decision="reject"
    )

    assert called == []  # 拒绝不产生任何外呼
    assert result.get("error") == "人工审批已拒绝，流程中止"
    # settle 已落 denied 调用（reject 不落 grant）
    assert await _grant_rows(_maker) == []
    calls = await _calls(_maker)
    assert len(calls) == 1 and calls[0].status == "denied"
    # 原挂起 step 标记已拒绝（供前端显示 ✗，非未决 ⏳）
    await_steps = [s for s in result["steps"] if s.get("status") == "awaiting"]
    assert len(await_steps) == 1
    assert await_steps[0].get("decision", {}).get("decision") == "reject"
