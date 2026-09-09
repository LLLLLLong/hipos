"""出站幂等 + 失败重试最小版单测。

覆盖：幂等动作确定性幂等键；同 key 成功记录去重重放不真实外呼；失败记录不拦重试；
非幂等零回归（无 key、不查重）；失败调用 retry 服务（就地回写 + 逆 field_map 重建 +
幂等键复用）；retry 前置守卫 404/409。
共享 hipos_test PG 库（drop_all+create_all 隔离）；mock httpx.AsyncClient 不真实外呼。
"""

import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.agent.workflow_executor import _derive_idempotency_key
from src.crud.connector_repository import ConnectorCallRepository
from src.infra.database import Base
from src.models.connector import Connector, ConnectorAction, ConnectorCall
from src.services.connector_service import ConnectorRetryError, retry_connector_call

# 公网 IP 字面量：过 _validate_url 的 SSRF 白名单（外呼被 mock，不真实发送）
_BASE = "http://93.184.216.34"
_SUCCESS_TEXT = '{"ok": true, "ticket_no": "T1"}'


class _FakeResponse:
    """伪响应：固定文本/状态/content-type。"""

    def __init__(self, text: str = _SUCCESS_TEXT, status: int = 200) -> None:
        self.text = text
        self.status_code = status
        self.headers = {"content-type": "application/json"}


class _FakeClient:
    """伪 httpx.AsyncClient：记录请求，返回预设响应（不真实网络调用）。"""

    last: dict | None = None

    def __init__(self, resp: _FakeResponse | None = None, **_: object) -> None:
        self.resp = resp or _FakeResponse()

    async def __aenter__(self) -> "_FakeClient":
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    async def request(self, method: str, url: str,
                      headers: dict | None = None, json: object = None) -> _FakeResponse:
        type(self).last = {"method": method, "url": url, "headers": headers, "json": json}
        return self.resp


def _patch_http(monkeypatch, called: list) -> None:
    """把 httpx.AsyncClient 换成伪客户端；called 记录外呼次数。"""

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


def _connector(*, field_map: dict | None = None) -> Connector:
    """构造连接器行（rest 类型，公网地址）。"""
    return Connector(
        id=uuid.uuid4(), code=f"conn-{uuid.uuid4().hex[:6]}",
        name=f"连接器-{uuid.uuid4().hex[:6]}", base_url=_BASE,
        type="rest", auth_type="none", field_map=field_map or {}, is_active=True,
    )


def _action(connector_id: uuid.UUID, *, idempotent: bool = True,
            path: str = "/v1/tickets/{id}") -> ConnectorAction:
    """构造幂等动作（默认），method/path/入参契约固定以便 key 确定性断言。"""
    return ConnectorAction(
        id=uuid.uuid4(), connector_id=connector_id, code="act-ticket", name="act-ticket",
        method="POST", path=path,
        params_schema=[{"name": "id", "type": "int", "required": True}],
        danger="write", idempotent=idempotent, output_fields=None, is_active=True,
    )


async def _seed(_maker, rows: list) -> None:
    """把构造好的模型行写入独立内存库。"""
    async with _maker() as db:
        db.add_all(rows)
        await db.commit()


def _node_data(connector_id: uuid.UUID, action_id: uuid.UUID) -> dict:
    """构造 connector 节点 data（同参数重放），供 exec_connector 直接调用。"""
    return {
        "connector_id": str(connector_id),
        "action_id": str(action_id),
        "async_mode": False,
        "params": [{"name": "id", "value": "42"}],
    }


async def _calls(_maker) -> list[ConnectorCall]:
    """读取库内全部 ConnectorCall（按创建时间升序）。"""
    async with _maker() as db:
        rows = (await db.execute(
            select(ConnectorCall).order_by(ConnectorCall.created_at.asc())
        )).scalars().all()
    return list(rows)


# ── 幂等键确定性 + 落库 ─────────────────────────────────


async def test_idempotent_action_records_stable_key(monkeypatch, _maker):
    """幂等动作：落库记录的幂等键 = 确定性推导值（同参数重放同 key）。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id)
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    _patch_http(monkeypatch, [])

    step = await exec_connector("n1", _node_data(connector.id, action.id), {})

    assert step["status"] == "ok"
    rows = await _calls(_maker)
    assert len(rows) == 1
    expected = _derive_idempotency_key(connector.id, action.code, {"id": 42})
    assert rows[0].idempotency_key == expected
    assert len(expected) == 32
    # 幂等键出站：首次真实外呼请求头携带与落库同值的 Idempotency-Key
    assert _FakeClient.last is not None
    assert _FakeClient.last["headers"].get("Idempotency-Key") == expected


# ── 同 key 成功记录 → 重放去重，不真实外呼 ──────────────────


async def test_idempotent_replay_no_external_and_returns_original(monkeypatch, _maker):
    """同 key 已有成功记录：第二次执行不再真实外呼、不新增记录、返回原响应。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id)
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    calls_hit: list = []
    _patch_http(monkeypatch, calls_hit)

    first = await exec_connector("n1", _node_data(connector.id, action.id), {})
    second = await exec_connector("n2", _node_data(connector.id, action.id), {})

    assert first["status"] == "ok"
    assert second["status"] == "ok"
    # 第二次走重放：无外呼（calls_hit 仍为 1）、无新增记录、结果等于第一次响应
    assert len(calls_hit) == 1
    rows = await _calls(_maker)
    assert len(rows) == 1
    assert second["result"] == _SUCCESS_TEXT
    assert second["status_code"] == 200
    assert second["outputs"]["body"] == _SUCCESS_TEXT


# ── 失败记录不拦重试：同 key failed 仍真实外呼建成功记录 ──────


async def test_failed_record_does_not_block_idempotent_exec(monkeypatch, _maker):
    """同 key 仅有 failed 记录：去重守卫不命中 → 真实外呼并新增成功记录。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id)
    key = _derive_idempotency_key(connector.id, action.code, {"id": 42})
    failed = ConnectorCall(
        id=uuid.uuid4(), connector_id=connector.id, action_id=action.id,
        action_code=action.code, idempotency_key=key, status="failed",
        request_payload={"id": 42}, error="连接器调用失败",
    )
    await _seed(_maker, [connector, action, failed])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    calls_hit: list = []
    _patch_http(monkeypatch, calls_hit)

    step = await exec_connector("n1", _node_data(connector.id, action.id), {})

    assert step["status"] == "ok"
    assert len(calls_hit) == 1  # 失败记录不拦重试 → 真实外呼
    rows = await _calls(_maker)
    assert len(rows) == 2
    assert rows[1].status == "success"
    assert rows[1].idempotency_key == key


# ── 非幂等零回归 ──────────────────────────────────────────


async def test_non_idempotent_action_no_key_no_dedup(monkeypatch, _maker):
    """非幂等动作：不生成 key、不查重，同参数两次都真实外呼、各落一条记录。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id, idempotent=False)
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    calls_hit: list = []
    _patch_http(monkeypatch, calls_hit)

    r1 = await exec_connector("n1", _node_data(connector.id, action.id), {})
    r2 = await exec_connector("n2", _node_data(connector.id, action.id), {})

    assert r1["status"] == "ok" and r2["status"] == "ok"
    assert len(calls_hit) == 2  # 无去重 → 两次都真实外呼
    rows = await _calls(_maker)
    assert len(rows) == 2
    assert all(row.idempotency_key is None for row in rows)
    # 非幂等动作不带幂等键，出站请求头不含 Idempotency-Key
    assert _FakeClient.last is not None
    assert "Idempotency-Key" not in (_FakeClient.last["headers"] or {})


# ── retry 服务：失败重试成功就地回写 ─────────────────────────


async def _seed_failed_call(
    connector: Connector, action: ConnectorAction, *, key: str | None = "k-retry-1",
    request_payload: dict | None = None,
) -> ConnectorCall:
    """构造一条 failed ConnectorCall（供重试用）。"""
    return ConnectorCall(
        id=uuid.uuid4(), connector_id=connector.id, action_id=action.id,
        action_code=action.code, idempotency_key=key, status="failed",
        request_payload=request_payload if request_payload is not None else {"id": 42},
        error="连接器调用失败",
    )


async def test_retry_failed_call_success_updates_in_place(monkeypatch, _maker):
    """失败调用重试成功：真实外呼一次、就地回写同一条记录（不新增）、幂等键复用。"""
    connector = _connector()
    action = _action(connector.id)
    failed = await _seed_failed_call(connector, action)
    await _seed(_maker, [connector, action, failed])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    calls_hit: list = []
    _patch_http(monkeypatch, calls_hit)

    result = await retry_connector_call(failed.id)

    assert result["status"] == "success"
    assert result["id"] == str(failed.id)
    assert result["http_status"] == 200
    assert result["response_payload"] == _SUCCESS_TEXT
    assert result["error"] is None
    assert len(calls_hit) == 1
    # 就地回写：仍只有一条记录（含原 failed）、幂等键复用不新增历史噪音
    rows = await _calls(_maker)
    assert len(rows) == 1
    assert rows[0].id == failed.id
    assert rows[0].status == "success"
    assert rows[0].idempotency_key == "k-retry-1"
    # 重试复用 data.idempotency_key → 出站头与落库键天然一致
    assert _FakeClient.last is not None
    assert _FakeClient.last["headers"].get("Idempotency-Key") == "k-retry-1"


async def test_retry_rebuilds_via_inverse_field_map(monkeypatch, _maker):
    """field_map 逆映射重建：request_payload 存映射后键，重试还原业务参数名并重发同请求。"""
    connector = _connector(field_map={"description": "content"})
    action = ConnectorAction(
        id=uuid.uuid4(), connector_id=connector.id, code="act-desc", name="act-desc",
        method="POST", path="/v1/note",
        params_schema=[{"name": "description", "type": "string", "required": True}],
        danger="write", idempotent=True, output_fields=None, is_active=True,
    )
    failed = ConnectorCall(
        id=uuid.uuid4(), connector_id=connector.id, action_id=action.id,
        action_code=action.code, idempotency_key="k-map", status="failed",
        request_payload={"content": "hello"}, error="连接器调用失败",
    )
    await _seed(_maker, [connector, action, failed])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    _patch_http(monkeypatch, [])

    result = await retry_connector_call(failed.id)

    assert result["status"] == "success"
    # 重建后经校验 + field_map 正向映射，重发的请求体与失败记录一致
    assert _FakeClient.last["json"] == {"content": "hello"}
    assert _FakeClient.last["url"].endswith("/v1/note")


async def test_retry_guards(monkeypatch, _maker):
    """retry 守卫：记录不存在 404；非 failed 状态 409。"""
    connector = _connector()
    action = _action(connector.id)
    success = ConnectorCall(
        id=uuid.uuid4(), connector_id=connector.id, action_id=action.id,
        action_code=action.code, idempotency_key="k-ok", status="success",
        request_payload={"id": 42},
    )
    await _seed(_maker, [connector, action, success])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)

    with pytest.raises(ConnectorRetryError) as missing:
        await retry_connector_call(uuid.uuid4())
    assert missing.value.status_code == 404

    with pytest.raises(ConnectorRetryError) as not_failed:
        await retry_connector_call(success.id)
    assert not_failed.value.status_code == 409
    assert "仅失败状态的调用可重试" in not_failed.value.detail


# ── 并发同 key 双写：success 部分唯一索引判负 → IntegrityError 兜底重放 ────


async def test_concurrent_same_key_integrity_error_adopts_winner(monkeypatch, _maker):
    """同 key 并发双写：create 撞唯一冲突后回查胜者 success，采纳其响应，不炸不新增记录。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id)
    key = _derive_idempotency_key(connector.id, action.code, {"id": 42})
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    _patch_http(monkeypatch, [])

    orig_create = ConnectorCallRepository.create
    seeded = False

    async def _collide(repo_self, data: dict) -> ConnectorCall:
        """模拟并发赢家：守卫已通过后、本会话提交前它已落同 key success（独立会话提交），
        本会话再插即撞部分唯一索引抛 IntegrityError。"""
        nonlocal seeded
        if not seeded and data.get("idempotency_key") == key:
            seeded = True
            winner = ConnectorCall(
                id=uuid.uuid4(), connector_id=connector.id, action_id=action.id,
                action_code=action.code, idempotency_key=key, status="success",
                request_payload={"id": 42}, response_payload=_SUCCESS_TEXT,
                http_status=200,
            )
            async with _maker() as wdb:
                wdb.add(winner)
                await wdb.commit()
            raise IntegrityError("INSERT INTO connector_calls", {}, Exception("dup"))
        return await orig_create(repo_self, data)

    monkeypatch.setattr(ConnectorCallRepository, "create", _collide)

    step = await exec_connector("n1", _node_data(connector.id, action.id), {})

    assert step["status"] == "ok"
    assert step["status_code"] == 200
    assert step["result"] == _SUCCESS_TEXT  # 采纳赢家响应，输出与去重重放一致
    rows = await _calls(_maker)
    assert len(rows) == 1  # 判负方不新增记录
    assert rows[0].status == "success"
    assert rows[0].idempotency_key == key
