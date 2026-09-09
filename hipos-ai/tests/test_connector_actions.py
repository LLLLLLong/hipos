"""连接器动作执行 + JSON 结构化回执单测 —— 动作分支/参数校验/零回归。

覆盖：动作分支命中（含路径占位替换、JSON 输出结构化）、缺必填、类型错、
非本连接器动作拒绝、未带 action_id 保持 REST 裸调零回归、JSON 结构化 parse_json 开关。
共享 hipos_test PG 库（drop_all+create_all 隔离）；mock httpx.AsyncClient 不真实外呼。
"""

import uuid

import httpx
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.infra.database import Base
from src.models.connector import Connector, ConnectorAction, ConnectorCall

# 公网 IP 字面量：过 _validate_url 的 SSRF 白名单（外呼被 mock，不真实发送）
_BASE = "http://93.184.216.34"


class _FakeResponse:
    """伪响应：固定文本/状态/content-type，供 JSON 结构化判定。"""

    def __init__(self, text: str = "{}", status: int = 200,
                 content_type: str = "application/json") -> None:
        self.text = text
        self.status_code = status
        self.headers = {"content-type": content_type}


class _FakeClient:
    """伪 httpx.AsyncClient：记录最近一次请求，返回预设响应（不做真实网络调用）。"""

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


def _patch_fake(monkeypatch, text: str = "{}", content_type: str = "application/json",
                status: int = 200) -> None:
    """把 httpx.AsyncClient 换成伪客户端（返回预设响应），并记录 external 请求是否被触发。"""
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda *a, **k: _FakeClient(_FakeResponse(text, status, content_type)))


@pytest_asyncio.fixture
async def _maker(db_url):
    """共享测试库重建空表，返回可写 sessionmaker。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    await engine.dispose()


def _connector(*, base_url: str = _BASE, type: str = "rest",
               field_map: dict | None = None) -> Connector:
    """构造连接器行（显式 id 供 Action FK 直接引用）。"""
    return Connector(
        id=uuid.uuid4(), code=f"conn-{uuid.uuid4().hex[:6]}",
        name=f"连接器-{uuid.uuid4().hex[:6]}", base_url=base_url,
        type=type, auth_type="none", field_map=field_map or {}, is_active=True,
    )


def _action(connector_id: uuid.UUID, *, code: str = "act-ticket",
            method: str = "POST", path: str = "/v1/tickets",
            params_schema: list | None = None, danger: str = "write") -> ConnectorAction:
    """构造动作行（method/path/入参契约随参数可调）。"""
    return ConnectorAction(
        id=uuid.uuid4(), connector_id=connector_id, code=code, name=code,
        method=method, path=path,
        params_schema=params_schema if params_schema is not None
        else [{"name": "id", "type": "int", "required": True}],
        danger=danger, idempotent=False, output_fields=None, is_active=True,
    )


async def _seed(_maker, rows: list) -> None:
    """把构造好的模型行写入独立内存库。"""
    async with _maker() as db:
        db.add_all(rows)
        await db.commit()


async def _count_calls(_maker) -> int:
    """统计已落库的 ConnectorCall 条数。"""
    async with _maker() as db:
        return len((await db.execute(select(ConnectorCall))).scalars().all())


def _request(connector_id: uuid.UUID, action_id: uuid.UUID | None = None, **extra) -> dict:
    """构造 connector 节点 data（params 由调用方经 extra 覆盖）。"""
    data: dict = {"connector_id": str(connector_id), "async_mode": False, "params": []}
    if action_id:
        data["action_id"] = str(action_id)
    data.update(extra)
    return data


# ── 动作分支命中 + JSON 结构化 ───────────────────────────


async def test_action_branch_hits_and_records(monkeypatch, _maker):
    """动作分支：method/path 从动作取、{id} 占位替换、参数按 schema 转 int、
    回执 JSON 顶层字段入 outputs、ConnectorCall 落 action_id/action_code。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(
        connector.id, code="act-ticket", method="POST", path="/v1/tickets/{id}",
        params_schema=[{"name": "id", "type": "int", "required": True}], danger="write",
    )
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    _patch_fake(monkeypatch, text='{"ok": true, "ticket_no": "T1"}')

    step = await exec_connector("n1", _request(
        connector.id, action.id, params=[{"name": "id", "value": "42"}],
    ), {})

    assert step["status"] == "ok"
    assert _FakeClient.last["url"].endswith("/v1/tickets/42")  # {id} 占位替换
    assert _FakeClient.last["json"] == {"id": 42}  # 按 schema int 转类型
    # JSON 顶层字段入 outputs，body/status_code 保留
    assert step["outputs"]["ok"] is True
    assert step["outputs"]["ticket_no"] == "T1"
    assert step["outputs"]["status_code"] == 200

    async with _maker() as db:
        row = (await db.execute(select(ConnectorCall))).scalar_one()
    assert row.action_id == action.id
    assert row.action_code == "act-ticket"
    assert row.request_payload == {"id": 42}


async def test_action_path_no_placeholder(monkeypatch, _maker):
    """动作 path 无占位时直接取动作值；text/plain 不结构化仅 body/status_code。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(
        connector.id, code="act-simple", path="/v1/list",
        params_schema=[{"name": "kw", "type": "string", "required": False}],
    )
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    _patch_fake(monkeypatch, text="plain text", content_type="text/plain")

    step = await exec_connector("n1", _request(
        connector.id, action.id, params=[{"name": "kw", "value": "hello"}],
    ), {})

    assert step["status"] == "ok"
    assert _FakeClient.last["url"].endswith("/v1/list")
    assert set(step["outputs"]) == {"body", "status_code"}


# ── 参数校验失败路径 ───────────────────────────────────────


async def test_action_missing_required_param_errors(monkeypatch, _maker):
    """缺必填参数 → status=error、可读消息、不发起 HTTP、不落调用记录。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id, code="act-required")
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    called: list = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: (_FakeClient(), called.append(1)))

    step = await exec_connector("n1", _request(connector.id, action.id), {})

    assert step["status"] == "error"
    assert "缺少必填参数 id" in step["error"]
    assert called == []
    assert await _count_calls(_maker) == 0


async def test_action_wrong_type_errors(monkeypatch, _maker):
    """类型不符（int 传 'abc'）→ status=error、可读消息、不发请求。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector()
    action = _action(connector.id, code="act-int")
    await _seed(_maker, [connector, action])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    called: list = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: (_FakeClient(), called.append(1)))

    step = await exec_connector("n1", _request(
        connector.id, action.id, params=[{"name": "id", "value": "abc"}],
    ), {})

    assert step["status"] == "error"
    assert "参数 id 类型应为 int" in step["error"]
    assert called == []


async def test_action_of_other_connector_rejected(monkeypatch, _maker):
    """动作归属另一连接器 → status=error、可读消息、不发请求。"""
    from src.agent.workflow_executor import exec_connector

    connector_a = _connector()
    connector_b = _connector()
    action_b = _action(connector_b.id, code="act-of-b")
    await _seed(_maker, [connector_a, connector_b, action_b])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    called: list = []
    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: (_FakeClient(), called.append(1)))

    step = await exec_connector("n1", _request(connector_a.id, action_b.id), {})

    assert step["status"] == "error"
    assert "动作不属于该连接器" in step["error"]
    assert called == []


# ── 未带 action_id：REST 裸调零回归 ─────────────────────────


async def test_no_action_keeps_rest_bare_call(monkeypatch, _maker):
    """未带 action_id → 沿用节点 method/path/params 裸调（旧行为不变）。"""
    from src.agent.workflow_executor import exec_connector

    connector = _connector(type="rest")
    await _seed(_maker, [connector])
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", _maker)
    _patch_fake(monkeypatch, text="plain", content_type="text/plain")

    step = await exec_connector("n1", _request(
        connector.id, method="PUT", path="/v1/custom",
        params=[{"name": "note", "value": "hi"}],
    ), {})

    assert step["status"] == "ok"
    assert _FakeClient.last["method"] == "PUT"
    assert _FakeClient.last["url"].endswith("/v1/custom")
    assert _FakeClient.last["json"] == {"note": "hi"}


# ── http 节点 JSON 解析开关 ──────────────────────────────


async def test_http_node_json_outputs_and_switch(monkeypatch):
    """http 节点：parse_json 开（默认）JSON 顶层入 outputs；关则仅 body/status_code。"""
    from src.agent.workflow_executor import _exec_http

    _patch_fake(monkeypatch, text='{"a": 1, "b": [1, 2]}')
    base = {"nodeType": "http", "url": f"{_BASE}/x", "method": "GET"}

    on = await _exec_http("n1", {**base, "parse_json": True}, {})
    assert on["status"] == "ok"
    assert on["outputs"]["a"] == 1
    assert on["outputs"]["b"] == [1, 2]

    off = await _exec_http("n2", {**base, "parse_json": False}, {})
    assert set(off["outputs"]) == {"body", "status_code"}


async def test_http_node_list_json_wraps_value(monkeypatch):
    """JSON 列表/标量响应包 {value: ...} 结构化。"""
    from src.agent.workflow_executor import _exec_http

    _patch_fake(monkeypatch, text="[1, 2, 3]")
    step = await _exec_http("n1", {"nodeType": "http", "url": f"{_BASE}/list",
                                   "method": "GET", "parse_json": True}, {})
    assert step["outputs"]["value"] == [1, 2, 3]
