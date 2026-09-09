"""动作级授权闸 + 被拒对账/授权重放最小版单测。

覆盖：
- read 动作放行（流程归属在也不拦）；write/destructive 无 grant → 拒绝（不真实外呼、
  落 denied 记录含流程/执行归因 + 固定文案）
- write grant=max_danger=write 放行；destructive 需 grant=destructive（write 上限不足仍拒）
- 幂等缓存重放（成功记录命中，无外呼）不被闸拦；无流程归属/失败重试路径跳过闸（零回归）
- denial_ledger/list_denied 对账（grouped 计数 + 明细过滤）
- replay_denied_connector_call 闭环：upsert grant 后原地重跑成功，grant 持久生效
共享 hipos_test PG 库（drop_all+create_all 隔离）；mock httpx.AsyncClient 不真实外呼。
"""

import uuid

import httpx
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.agent.workflow_executor import exec_connector
from src.crud.connector_grant_repository import ConnectorActionGrantRepository
from src.crud.connector_repository import ConnectorCallRepository
from src.infra.database import Base
from src.models.connector import Connector, ConnectorAction, ConnectorActionGrant, ConnectorCall
from src.models.workflow import Workflow
from src.services.connector_service import ConnectorRetryError, replay_denied_connector_call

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


def _patch_env(monkeypatch, maker, called: list) -> None:
    """替换执行器/服务的 AsyncSessionLocal 与 httpx（called 记录外呼次数）。"""
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", maker)

    def _factory(*_: object, **__: object) -> _FakeClient:
        called.append(1)
        return _FakeClient()

    monkeypatch.setattr(httpx, "AsyncClient", _factory)


@pytest_asyncio.fixture
async def _maker(db_url):
    """共享测试库重建空表，返回可写 sessionmaker。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


def _workflow() -> Workflow:
    """构造已启用流程行（grant/denied 记录的 workflow 外键指向）。"""
    return Workflow(
        id=uuid.uuid4(),
        code=f"WF-{uuid.uuid4().hex[:6].upper()}",
        name=f"wf-{uuid.uuid4().hex[:6]}",
        status="active",
        is_active=True,
        flow_definition={"nodes": []},
    )


def _connector() -> Connector:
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


def _action(
    connector_id: uuid.UUID, *, danger: str, idempotent: bool = False, code: str | None = None
) -> ConnectorAction:
    """构造动作（可指定危险级/幂等/唯一 code）。"""
    return ConnectorAction(
        id=uuid.uuid4(),
        connector_id=connector_id,
        code=code or f"act-{uuid.uuid4().hex[:6]}",
        name="act",
        method="POST",
        path="/v1/things",
        params_schema=[],
        danger=danger,
        idempotent=idempotent,
        output_fields=None,
        is_active=True,
    )


def _node_data(connector_id: uuid.UUID, action_id: uuid.UUID) -> dict:
    """构造 connector 节点 data，供 exec_connector 直接调用。"""
    return {
        "connector_id": str(connector_id),
        "action_id": str(action_id),
        "async_mode": False,
        "params": [],
    }


def _flow_context(workflow_id: uuid.UUID, execution_id: uuid.UUID) -> dict:
    """模拟 execute_workflow 播种的流程归属 context。"""
    return {
        "_usage_workflow_id": workflow_id,
        "_usage_execution_id": execution_id,
        "_usage_user_id": None,
    }


async def _seed(_maker, rows: list) -> None:
    """父行(流程/连接器/动作)先落库，子行(调用/授权)后落库。

    SQLAlchemy flush 对无 relationship 的表间不保证按 FK 排序——同一 commit 内新建
    Workflow 与引用它的 ConnectorCall/ConnectorActionGrant 时，子行可能先于父行落库，
    被 PG 即时外键拒绝。
    """
    parents = [r for r in rows if not isinstance(r, (ConnectorCall, ConnectorActionGrant))]
    children = [r for r in rows if isinstance(r, (ConnectorCall, ConnectorActionGrant))]
    for group in (parents, children):
        if not group:
            continue
        async with _maker() as db:
            db.add_all(group)
            await db.commit()


async def _grant_rows(_maker) -> list[ConnectorActionGrant]:
    """读库内全部授权行。"""
    async with _maker() as db:
        return list((await db.execute(select(ConnectorActionGrant))).scalars().all())


async def _connector_calls(_maker) -> list[ConnectorCall]:
    """读库内全部调用记录。"""
    async with _maker() as db:
        return list((await db.execute(select(ConnectorCall))).scalars().all())


# ── 授权闸：read 放行 / write·destructive 无 grant 拒绝 ───────


async def test_read_action_passes_without_grant(monkeypatch, _maker):
    """read 动作：流程归属在也不查 grant，真实外呼成功。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="read")
    await _seed(_maker, [wf, conn, action])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    step = await exec_connector(
        "n1", _node_data(conn.id, action.id), _flow_context(wf.id, uuid.uuid4())
    )
    assert called == [1] and step["status"] == "ok"


async def test_write_without_grant_denied_no_outbound(monkeypatch, _maker):
    """write 动作无 grant：闸拒绝——不外呼，落 denied 记录带流程/执行归因，固定文案。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="write")
    await _seed(_maker, [wf, conn, action])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    execution_id = uuid.uuid4()
    step = await exec_connector(
        "n1", _node_data(conn.id, action.id), _flow_context(wf.id, execution_id)
    )
    assert called == []  # 未产生任何外呼
    assert step["status"] == "denied" and "未获流程授权" in step["result"]
    rows = await _connector_calls(_maker)
    assert len(rows) == 1
    row = rows[0]
    # 归因断言 workflow_id（flow 行先于执行已存在）；execution_id 列不落值（见 executor 注释）
    assert row.status == "denied" and row.workflow_id == wf.id
    assert row.action_code == action.code
    assert row.error and "未获流程授权" in row.error


async def test_write_with_grant_passes(monkeypatch, _maker):
    """write 动作 + max_danger=write grant：闸放行，真实外呼。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="write")
    grant = ConnectorActionGrant(
        workflow_id=wf.id,
        connector_id=conn.id,
        action_code=action.code,
        max_danger="write",
    )
    await _seed(_maker, [wf, conn, action, grant])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    step = await exec_connector(
        "n1", _node_data(conn.id, action.id), _flow_context(wf.id, uuid.uuid4())
    )
    assert called == [1] and step["status"] == "ok"


async def test_destructive_requires_destructive_grant(monkeypatch, _maker):
    """destructive 动作：write 上限不足仍拒；destructive grant 才放行。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="destructive")
    grant_write = ConnectorActionGrant(
        workflow_id=wf.id,
        connector_id=conn.id,
        action_code=action.code,
        max_danger="write",
    )
    await _seed(_maker, [wf, conn, action, grant_write])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    step = await exec_connector(
        "n1", _node_data(conn.id, action.id), _flow_context(wf.id, uuid.uuid4())
    )
    assert called == [] and step["status"] == "denied"

    # 升到 destructive grant → 放行（同 (wf, conn, action) upsert 覆盖旧上限）
    async with _maker() as db:
        await ConnectorActionGrantRepository(db).upsert(wf.id, conn.id, action.code, "destructive")
        await db.commit()
    called2: list[int] = []
    _patch_env(monkeypatch, _maker, called2)
    step2 = await exec_connector(
        "n1", _node_data(conn.id, action.id), _flow_context(wf.id, uuid.uuid4())
    )
    assert called2 == [1] and step2["status"] == "ok"


# ── 闸作用域守卫：重放/裸调/重试不拦（零回归） ──────────────


async def test_idempotent_replay_not_gated(monkeypatch, _maker):
    """幂等成功记录命中 → 缓存重放无外呼；即便无 grant 也不被闸拦（只拦真实外呼）。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="write", idempotent=True)
    prior = ConnectorCall(
        id=uuid.uuid4(),
        connector_id=conn.id,
        action_id=action.id,
        action_code=action.code,
        idempotency_key="k-dup",
        status="success",
        request_payload={},
        response_payload=_OK_TEXT,
        http_status=200,
    )
    await _seed(_maker, [wf, conn, action, prior])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    data = _node_data(conn.id, action.id)
    data["idempotency_key"] = "k-dup"
    step = await exec_connector("n1", data, _flow_context(wf.id, uuid.uuid4()))
    assert called == [] and step["status"] == "ok"  # 纯重放不被闸
    assert len(await _connector_calls(_maker)) == 1  # 未新增 denied/重复记录


async def test_no_workflow_context_skips_gate(monkeypatch, _maker):
    """无流程归属（裸直调/未过 execute_workflow）：write 动作照常执行，零回归。"""
    conn = _connector()
    action = _action(conn.id, danger="write")
    await _seed(_maker, [conn, action])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    step = await exec_connector("n1", _node_data(conn.id, action.id), {})
    assert called == [1] and step["status"] == "ok"


async def test_retry_exempt_from_gate(monkeypatch, _maker):
    """失败重试（retry_call_id）不经闸：即便无 grant 也真实外呼并就地回写。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="destructive")
    failed = ConnectorCall(
        id=uuid.uuid4(),
        connector_id=conn.id,
        action_id=action.id,
        action_code=action.code,
        workflow_id=wf.id,
        status="failed",
        request_payload={},
        error="先前失败",
    )
    await _seed(_maker, [wf, conn, action, failed])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    step = await exec_connector(
        "n1",
        _node_data(conn.id, action.id),
        _flow_context(wf.id, uuid.uuid4()),
        retry_call_id=failed.id,
    )
    assert called == [1] and step["status"] == "ok"
    async with _maker() as db:
        refreshed = await ConnectorCallRepository(db).get_by_id(failed.id)
    assert refreshed is not None and refreshed.status == "success"  # 就地回写


# ── 被拒对账：denial_ledger / list_denied ─────────────────


async def test_denial_ledger_and_list(monkeypatch, _maker):
    """denied 对账：按 (连接器, 动作) 分组计数；明细可过滤。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="write")
    wf2 = _workflow()
    action2 = _action(conn.id, danger="write")
    await _seed(_maker, [wf, wf2, conn, action, action2])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    await exec_connector("n1", _node_data(conn.id, action.id), _flow_context(wf.id, uuid.uuid4()))
    await exec_connector("n2", _node_data(conn.id, action.id), _flow_context(wf.id, uuid.uuid4()))
    await exec_connector("n3", _node_data(conn.id, action2.id), _flow_context(wf2.id, uuid.uuid4()))
    async with _maker() as db:
        ledger = await ConnectorCallRepository(db).denial_ledger()
        rows, total = await ConnectorCallRepository(db).list_denied()
        sub, sub_total = await ConnectorCallRepository(db).list_denied(connector_id=conn.id)
    by = {(g["connector_id"], g["action_code"]): g for g in ledger}
    assert by[(str(conn.id), action.code)]["denied_count"] == 2
    assert by[(str(conn.id), action2.code)]["denied_count"] == 1
    assert total == 3 and all(r[0].status == "denied" for r in rows)
    assert sub_total == 3 and sub_total == len(sub)


# ── 授权重放闭环：upsert grant + 原地重跑 ──────────────────


async def test_replay_denied_closed_loop(monkeypatch, _maker):
    """denied 记录授权重放：upsert grant（持久生效）→ 原地重跑成功 → 记录回写 success。"""
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="write")
    denied = ConnectorCall(
        id=uuid.uuid4(),
        connector_id=conn.id,
        action_id=action.id,
        action_code=action.code,
        workflow_id=wf.id,
        status="denied",  # 不设 execution_id：本测试无对应执行行（与 executor 落 denied 一致）
        request_payload={},
        error="写/破坏性动作未获流程授权，已拒绝执行",
    )
    await _seed(_maker, [wf, conn, action, denied])
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)

    result = await replay_denied_connector_call(denied.id, user_id=None)

    assert called == [1]
    assert result["status"] == "success" and result["grant_id"]
    grants = await _grant_rows(_maker)
    assert len(grants) == 1 and grants[0].max_danger == "write"
    assert len(await _connector_calls(_maker)) == 1  # 未新增历史噪音


async def test_replay_denied_guards(monkeypatch, _maker):
    """授权重放守卫：非 denied 状态 409；无流程归属 409；不存在 404。"""
    called: list[int] = []
    _patch_env(monkeypatch, _maker, called)
    wf, conn = _workflow(), _connector()
    action = _action(conn.id, danger="write")
    success_call = ConnectorCall(
        id=uuid.uuid4(),
        connector_id=conn.id,
        action_id=action.id,
        action_code=action.code,
        status="success",
        request_payload={},
    )
    no_wf_call = ConnectorCall(
        id=uuid.uuid4(),
        connector_id=conn.id,
        action_id=action.id,
        action_code=action.code,
        status="denied",
        request_payload={},  # workflow_id 缺省 None
    )
    await _seed(_maker, [wf, conn, action, success_call, no_wf_call])
    for expected_code, cid in [(409, success_call.id), (409, no_wf_call.id)]:
        try:
            await replay_denied_connector_call(cid)
            raise AssertionError("应抛 ConnectorRetryError")
        except ConnectorRetryError as exc:
            assert exc.status_code == expected_code
    try:
        await replay_denied_connector_call(uuid.uuid4())
        raise AssertionError("应抛 404")
    except ConnectorRetryError as exc:
        assert exc.status_code == 404
