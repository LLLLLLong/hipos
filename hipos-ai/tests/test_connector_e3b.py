"""进站 at-least-once 去重 + 失败对账最小版单测。

覆盖：
- 进站去重键推导：client 幂等键头优先于规范化请求体 hash；语义等价 body 同键、语义不同异键
- consume_webhook_once：新键恰好触发一次 runner；同键重复投递命中唯一索引 → 幂等返回原结果
  不二次触发；处理中（响应未回填）占位返回也不重跑
- failure_ledger / list_failed：按 (连接器, 动作) 分组计数；明细过滤；success/无动作契约不混入
- batch_retry_connector_calls：顺序逐条复用单条 retry；成功/非 failed 409/不存在 404 混合，
  单条失败不中断整批，汇总全成败语义
共享 hipos_test PG 库（drop_all+create_all 隔离）；mock httpx.AsyncClient 不真实外呼。
"""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.crud.connector_repository import ConnectorCallRepository
from src.infra.database import Base
from src.models.connector import Connector, ConnectorAction, ConnectorCall
from src.models.webhook_delivery import WebhookDelivery
from src.models.workflow import Workflow
from src.services.connector_service import batch_retry_connector_calls
from src.services.webhook_delivery_service import (
    canonical_body_key,
    client_idempotency_key,
    consume_webhook_once,
    derive_delivery_key,
)

# 公网 IP 字面量：过 SSRF 白名单（外呼被 mock，不真实发送）
_BASE = "http://93.184.216.34"
_SUCCESS_TEXT = '{"ok": true, "ticket_no": "T1"}'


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
    """构造已发布且启用的 webhook 触发流程（trigger.path 固定）。"""
    return Workflow(
        id=uuid.uuid4(), code=f"WF-{uuid.uuid4().hex[:6].upper()}",
        name=f"wf-{uuid.uuid4().hex[:6]}", status="active", is_active=True,
        flow_definition={"nodes": [
            {"id": "start", "data": {
                "nodeType": "start", "trigger": {"type": "webhook", "path": "/hooks/x"}}}]},
    )


def _connector() -> Connector:
    """构造连接器行（rest 类型，公网地址）。"""
    return Connector(
        id=uuid.uuid4(), code=f"conn-{uuid.uuid4().hex[:6]}",
        name=f"连接器-{uuid.uuid4().hex[:6]}", base_url=_BASE,
        type="rest", auth_type="none", field_map={}, is_active=True,
    )


def _action(connector_id: uuid.UUID, code: str = "act-ticket") -> ConnectorAction:
    """构造幂等动作（code 需跨表唯一，故可传入区分）。"""
    return ConnectorAction(
        id=uuid.uuid4(), connector_id=connector_id, code=code, name=code,
        method="POST", path="/v1/tickets/{id}",
        params_schema=[{"name": "id", "type": "int", "required": True}],
        danger="write", idempotent=True, output_fields=None, is_active=True,
    )


def _failed_call(
    connector_id: uuid.UUID, action: ConnectorAction, *, payload: dict | None = None,
) -> ConnectorCall:
    """构造一条 failed ConnectorCall（可重试）。"""
    return ConnectorCall(
        id=uuid.uuid4(), connector_id=connector_id, action_id=action.id,
        action_code=action.code, idempotency_key=f"k-{uuid.uuid4().hex[:6]}",
        status="failed",
        request_payload=payload if payload is not None else {"id": 42},
        error="连接器调用失败",
    )


async def _seed(_maker, rows: list) -> None:
    """把构造好的模型行写入独立内存库。"""
    async with _maker() as db:
        db.add_all(rows)
        await db.commit()


async def _deliveries(_maker) -> list[WebhookDelivery]:
    """读库内全部投递去重记录。"""
    async with _maker() as db:
        rows = (await db.execute(select(WebhookDelivery))).scalars().all()
    return list(rows)


# ── 去重键推导：header 优先 + body 规范化 ─────────────────


def test_client_idempotency_key_header_priority():
    """client 幂等键：取首个非空头并去空白；缺省返回 None 回落 body hash。"""
    headers = {"Idempotency-Key": " evt-1 ", "X-Event-Id": "ignored"}
    assert client_idempotency_key(headers) == "evt-1"
    assert client_idempotency_key({"X-Event-Id": "e2"}) == "e2"
    assert client_idempotency_key({}) is None
    key, source = derive_delivery_key(headers, {"a": 1})
    assert source == "header"
    assert key == hashlib.sha256(b"evt-1").hexdigest()[:32]


def test_derive_body_hash_canonical_and_distinct():
    """规范化请求体 hash：语义等价（键序/空白不同）同键；语义不同异键。"""
    k1, s1 = derive_delivery_key({}, {"a": 1, "b": {"c": 2}})
    k2, s2 = derive_delivery_key({}, {"b": {"c": 2}, "a": 1})
    k3, s3 = derive_delivery_key({}, {"a": 2, "b": {"c": 2}})
    assert (s1, s2, s3) == ("body_hash", "body_hash", "body_hash")
    assert k1 == k2 != k3
    # 非 dict body 经 inputs 包装 {payload: v} 后规范化，值不同异键
    assert canonical_body_key({"payload": "ping"}) != canonical_body_key({"payload": "pong"})


# ── 进站去重消费：恰一次触发 + 重复投递幂等返回 ─────────────


async def test_webhook_delivery_fresh_then_replay_no_second_run(_maker):
    """同键：首次触发一次 runner；重复投递命中唯一索引 → 重放原结果，不二次触发。"""
    wf = _workflow()
    await _seed(_maker, [wf])
    runs: list[int] = []

    async def _runner() -> dict:
        runs.append(1)
        return {"workflow_id": str(wf.id), "output": "ok"}

    async with _maker() as db:
        payload1, replayed1 = await consume_webhook_once(db, wf, "k-evt-1", "header", _runner)
    assert replayed1 is False and len(runs) == 1 and payload1["output"] == "ok"

    async with _maker() as db:
        payload2, replayed2 = await consume_webhook_once(db, wf, "k-evt-1", "header", _runner)
    assert replayed2 is True and len(runs) == 1 and payload2 == payload1
    assert len(await _deliveries(_maker)) == 1  # 判负方不新增登记行


async def test_webhook_delivery_replay_inflight_does_not_run(_maker):
    """同键既有登记但响应未回填（处理中/崩溃残留）：返回占位不重跑（at-least-once 不双触发）。"""
    wf = _workflow()
    # 父行 wf 先落库再插 delivery（PG 即时外键，父子须分次 commit）
    await _seed(_maker, [wf])
    await _seed(_maker, [WebhookDelivery(workflow_id=wf.id, dedup_key="k-inflight",
                                         key_source="header")])
    runs: list[int] = []

    async def _runner() -> dict:
        runs.append(1)
        return {"workflow_id": str(wf.id)}

    async with _maker() as db:
        payload, replayed = await consume_webhook_once(db, wf, "k-inflight", "header", _runner)
    assert replayed is True and runs == [] and payload["status"] == "processing"


async def test_expired_crash_residue_reclaimed_and_reruns(_maker):
    """崩溃残留（未回填且超 TTL）：惰性 reclaim——同键重投真正重跑；回填后恢复幂等不重放。"""
    wf = _workflow()
    stale = WebhookDelivery(
        workflow_id=wf.id, dedup_key="k-crash", key_source="header",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None)
        - timedelta(seconds=700),
    )
    # 父行 wf 先落库再插 delivery（同 inflight 测试，PG 即时外键）
    await _seed(_maker, [wf])
    await _seed(_maker, [stale])
    runs: list[int] = []

    async def _runner() -> dict:
        runs.append(1)
        return {"workflow_id": str(wf.id), "output": "recovered"}

    async with _maker() as db:
        payload, replayed = await consume_webhook_once(db, wf, "k-crash", "header", _runner)
    # 残留行被删除重登：本次真正执行；库内仍仅一条
    assert replayed is False and runs == [1] and payload["output"] == "recovered"
    assert len(await _deliveries(_maker)) == 1

    # 回填后同键再次投递：幂等重放原结果，不再执行
    async with _maker() as db:
        again, replayed2 = await consume_webhook_once(db, wf, "k-crash", "header", _runner)
    assert replayed2 is True and runs == [1] and again["output"] == "recovered"


# ── 失败对账仓库：分组计数 + failed 明细 ────────────────────


async def test_failure_ledger_groups_by_connector_action(_maker):
    """ledger：按 (连接器, 动作) 聚合 failed；success 与无动作契约（action_code 空）不混入。"""
    conn1, conn2 = _connector(), _connector()
    act1, act2, act3 = _action(conn1.id, "act-ticket"), _action(conn1.id, "act-other"), \
        _action(conn2.id, "act-notify")
    rows = [
        conn1, conn2, act1, act2, act3,
        _failed_call(conn1.id, act1),
        _failed_call(conn1.id, act1),
        _failed_call(conn1.id, act2),
        _failed_call(conn2.id, act3),
    ]
    # success（不算）与 action_code 为空（无契约不可重试，不算）
    rows.append(ConnectorCall(
        id=uuid.uuid4(), connector_id=conn1.id, action_id=act1.id,
        action_code=act1.code, status="success", request_payload={"id": 1},
    ))
    rows.append(ConnectorCall(
        id=uuid.uuid4(), connector_id=conn2.id, action_id=None, action_code=None,
        status="failed", request_payload={"id": 2}, error="x",
    ))
    await _seed(_maker, rows)

    async with _maker() as db:
        ledger = await ConnectorCallRepository(db).failure_ledger()
    by = {(g["connector_id"], g["action_code"]): g for g in ledger}
    assert by[(str(conn1.id), "act-ticket")]["failed_count"] == 2
    assert by[(str(conn1.id), "act-ticket")]["connector_name"] == conn1.name
    assert by[(str(conn1.id), "act-other")]["failed_count"] == 1
    assert by[(str(conn2.id), "act-notify")]["failed_count"] == 1
    assert len(ledger) == 3  # success + 无 action_code 的 failed 都不入账


async def test_list_failed_filters_and_paginates(_maker):
    """list_failed：跨连接器 failed 明细带连接器名；可按连接器/动作过滤；success 不入列。"""
    conn1, conn2 = _connector(), _connector()
    act1, act2 = _action(conn1.id, "act-ticket"), _action(conn2.id, "act-notify")
    call1 = _failed_call(conn1.id, act1)
    call2 = _failed_call(conn1.id, act1)
    call3 = _failed_call(conn2.id, act2)
    ok = ConnectorCall(
        id=uuid.uuid4(), connector_id=conn2.id, action_id=act2.id,
        action_code=act2.code, status="success", request_payload={"id": 1},
    )
    await _seed(_maker, [conn1, conn2, act1, act2, call1, call2, call3, ok])

    async with _maker() as db:
        repo = ConnectorCallRepository(db)
        all_rows, all_total = await repo.list_failed()
        sub_rows, sub_total = await repo.list_failed(connector_id=conn2.id)
    assert all_total == 3 and len(all_rows) == 3
    assert all(r[0].status == "failed" for r in all_rows)
    assert {r[1] for r in all_rows} == {conn1.name, conn2.name}
    assert sub_total == 1 and sub_rows[0][0].id == call3.id and sub_rows[0][1] == conn2.name


async def test_list_anomalies_merges_failed_and_denied(_maker):
    """list_anomalies：failed + denied 合并出列带连接器名；success / 无 action_code 排除。"""
    conn1, conn2 = _connector(), _connector()
    act1, act2 = _action(conn1.id, "act-ticket"), _action(conn2.id, "act-notify")
    failed1 = _failed_call(conn1.id, act1)
    failed2 = _failed_call(conn2.id, act2)
    denied = ConnectorCall(
        id=uuid.uuid4(), connector_id=conn1.id, action_id=act1.id,
        action_code=act1.code, status="denied", request_payload={"id": 7},
        error="未获流程授权（缺 grant）",
    )
    # 边界排除：success 不算异常；action_code 为空的 failed（无契约可重建）不入台账
    ok = ConnectorCall(
        id=uuid.uuid4(), connector_id=conn2.id, action_id=act2.id,
        action_code=act2.code, status="success", request_payload={"id": 1},
    )
    orphan_failed = ConnectorCall(
        id=uuid.uuid4(), connector_id=conn2.id, action_id=None, action_code=None,
        status="failed", request_payload={"id": 2}, error="x",
    )
    await _seed(
        _maker,
        [conn1, conn2, act1, act2, failed1, failed2, denied, ok, orphan_failed],
    )

    async with _maker() as db:
        repo = ConnectorCallRepository(db)
        rows, total = await repo.list_anomalies(page=1, page_size=10)
        page1, page1_total = await repo.list_anomalies(page=1, page_size=2)
    assert total == 3 and len(rows) == 3
    assert {r[0].status for r in rows} == {"failed", "denied"}
    name_by_id = {r[0].id: r[1] for r in rows}
    assert name_by_id[failed1.id] == conn1.name
    assert name_by_id[failed2.id] == conn2.name
    assert name_by_id[denied.id] == conn1.name
    assert page1_total == 3 and len(page1) == 2  # 分页：总数 3，第一页只回 2 行


# ── 批量重试服务：全成败语义，单条失败不中断整批 ────────────


class _FakeResponse:
    """伪响应：固定成功文本/200。"""

    def __init__(self) -> None:
        self.text = _SUCCESS_TEXT
        self.status_code = 200
        self.headers = {"content-type": "application/json"}


class _FakeClient:
    """伪 httpx.AsyncClient：不真实网络调用。"""

    def __init__(self, *_: object, **__: object) -> None:
        self.resp = _FakeResponse()

    async def __aenter__(self) -> "_FakeClient":
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    async def request(self, *_: object, **__: object) -> _FakeResponse:
        return self.resp


async def test_batch_retry_mixed_outcomes(monkeypatch, _maker):
    """批量重试：成功/非 failed(409)/不存在(404) 混合逐条处理；不中断整批、汇总正确。"""
    connector = _connector()
    action = _action(connector.id)
    failed = _failed_call(connector.id, action)
    done = ConnectorCall(
        id=uuid.uuid4(), connector_id=connector.id, action_id=action.id,
        action_code=action.code, idempotency_key="k-done", status="success",
        request_payload={"id": 1}, response_payload=_SUCCESS_TEXT, http_status=200,
    )
    await _seed(_maker, [connector, action, failed, done])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)

    def _fake_factory(*_: object, **__: object) -> _FakeClient:
        """伪 httpx.AsyncClient 工厂（exec_connector 以 timeout 关键字构造）。"""
        return _FakeClient()

    monkeypatch.setattr(httpx, "AsyncClient", _fake_factory)

    result = await batch_retry_connector_calls([failed.id, done.id, uuid.uuid4()])

    assert result["total"] == 3
    assert result["succeeded"] == 1 and result["failed"] == 2
    by_id = {r["call_id"]: r for r in result["results"]}
    assert by_id[str(failed.id)]["ok"] is True
    assert by_id[str(failed.id)]["call"]["status"] == "success"
    assert by_id[str(done.id)]["ok"] is False
    assert "仅失败状态的调用可重试" in by_id[str(done.id)]["error"]
    # 不存在 id → 单条 404 文案，不中断整批
    missing = [r for r in result["results"] if r["call_id"] != str(failed.id)
               and r["call_id"] != str(done.id)][0]
    assert missing["ok"] is False and missing["error"] == "调用不存在"
    # 成功重试就地回写：库内 failed 记录变 success，未新增历史噪音
    async with _maker() as db:
        total = (await db.execute(select(func.count()).select_from(ConnectorCall))).scalar()
    assert total == 2
