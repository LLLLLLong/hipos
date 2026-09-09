"""连接器动作 agent 工具测试。

ReAct agent 通过 call_connector_action 按业务语义调用 connector 动作（复用
exec_connector 动作分支），授权面对齐动作授权闸，零旁路：
- catalog 只列已启用连接器/动作
- read 动作直放（无 workflow 主体也可执行，落 success ConnectorCall）
- write/destructive + 无 workflow 归属（独立 agent）→ 工具前置拦截，落 denied 记录
  + audit（executor 闸对无流程归属调用整体跳过，此处不拦即裸外呼后门）
- write/destructive + workflow 归属（workflow agent 节点经 react_agent 注入）→ 闸
  按 (workflow,connector,action) grant 判定：有 grant 放行真外呼、无 grant 即拒
- react_agent 注入窗口：connector_subject 经 _invoke_tool 置位 connector_subject_var

共享 hipos_test PG 库（drop_all+create_all 隔离）+ mock httpx.AsyncClient 不真实外呼。
"""

import uuid

import httpx
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.agent.connector_tools import (
    _call_connector_action,
    _list_connector_actions,
    connector_subject_var,
    register_connector_action_tools,
)
from src.agent.react_agent import ReActAgent
from src.infra.database import Base
from src.models.audit_log import AuditLog
from src.models.connector import Connector, ConnectorAction, ConnectorActionGrant, ConnectorCall
from src.models.workflow import Workflow

register_connector_action_tools()  # 幂等；保障工具在 registry（模块级 import 或未触发时）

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


@pytest_asyncio.fixture
async def _maker(db_url, monkeypatch):
    """共享测试库重建空表，AsyncSessionLocal 指向同库，mock 外呼。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    # 工具/exec_connector 均在函数内延迟 import infra 源 → 指同库即可全链生效
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", maker)

    called: list[int] = []

    def _factory(*_: object, **__: object) -> _FakeClient:
        called.append(1)
        return _FakeClient()

    monkeypatch.setattr(httpx, "AsyncClient", _factory)
    yield maker, called
    await engine.dispose()


def _workflow_row() -> Workflow:
    """构造已启用流程行（grant 的 workflow 外键指向）。"""
    return Workflow(
        id=uuid.uuid4(),
        code=f"WF-{uuid.uuid4().hex[:6].upper()}",
        name=f"wf-{uuid.uuid4().hex[:6]}",
        status="active",
        is_active=True,
        flow_definition={"nodes": []},
    )


def _connector_row(*, is_active: bool = True) -> Connector:
    """构造连接器行（rest 类型，公网地址）。"""
    return Connector(
        id=uuid.uuid4(),
        code=f"conn-{uuid.uuid4().hex[:6]}",
        name=f"连接器-{uuid.uuid4().hex[:6]}",
        base_url=_BASE,
        type="rest",
        auth_type="none",
        field_map={},
        is_active=is_active,
    )


def _action_row(
    connector_id: uuid.UUID, *, danger: str = "read", is_active: bool = True, **kw: object
) -> ConnectorAction:
    """构造动作（默认 read 分级；入参 schema 一个必填 string 参数）。"""
    return ConnectorAction(
        id=uuid.uuid4(),
        connector_id=connector_id,
        code=f"act-{uuid.uuid4().hex[:6]}",
        name=str(kw.get("name") or "act"),
        method="POST",
        path="/v1/things",
        params_schema=[{"name": "thing_name", "type": "string", "required": True}],
        danger=danger,
        idempotent=False,
        output_fields=None,
        is_active=is_active,
    )


async def _seed(maker, rows: list) -> None:
    """把构造好的模型行写入测试库。"""
    async with maker() as db:
        db.add_all(rows)
        await db.commit()


async def _denied_calls(maker) -> list[ConnectorCall]:
    """读库内全部 denied 调用记录。"""
    async with maker() as db:
        return list(
            (
                await db.execute(
                    select(ConnectorCall).where(ConnectorCall.status == "denied")
                )
            )
            .scalars()
            .all()
        )


async def _denied_audits(maker) -> list[AuditLog]:
    """读库内 connector_action_denied 审计留痕。"""
    async with maker() as db:
        return list(
            (
                await db.execute(
                    select(AuditLog).where(AuditLog.action == "connector_action_denied")
                )
            )
            .scalars()
            .all()
        )


# ── 目录 ──────────────────────────────────────────────────────


async def test_catalog_lists_only_active_connector_actions(_maker):
    """catalog 只列已启用连接器 + 已启用动作（inactive 连接器整条排除）。"""
    maker, _ = _maker
    c1 = _connector_row()
    a1 = _action_row(c1.id, danger="write", name="写客户")
    a1.code = f"act-{uuid.uuid4().hex[:6]}"
    inactive_action = _action_row(c1.id, name="停用动作", is_active=False)
    c2 = _connector_row(is_active=False)
    a2 = _action_row(c2.id, name="停用连接器动作")
    await _seed(maker, [c1, a1, inactive_action, c2, a2])

    text = await _list_connector_actions()

    assert c1.name in text and a1.code in text
    assert f"write {a1.code}" in text  # 危险级标注
    assert "停用动作" not in text and inactive_action.code not in text
    assert c2.name not in text and a2.code not in text


# ── 执行：read 直放 / write 无归属前置拦截 / workflow 归属受闸 ──


async def test_agent_call_read_action_runs_without_subject(_maker):
    """read 动作 + 无 workflow 归属 → 直放：真实外呼一次落 success，返回响应体。"""
    maker, called = _maker
    conn = _connector_row()
    action = _action_row(conn.id, danger="read")
    await _seed(maker, [conn, action])
    # connector_subject_var 缺省 None（独立 agent）；显式确认无残留
    assert connector_subject_var.get() is None

    result = await _call_connector_action(
        str(conn.id), action.code, params={"thing_name": "台灯"}
    )

    assert called == [1]
    assert "ok" in result  # exec_connector 返回外部响应体文本
    async with maker() as db:
        calls = list((await db.execute(select(ConnectorCall))).scalars().all())
    assert len(calls) == 1 and calls[0].status == "success"
    assert calls[0].request_payload == {"thing_name": "台灯"}


async def test_agent_call_write_action_without_subject_blocked_and_recorded(_maker):
    """write + 独立 agent → 前置拦截：不外呼，落 denied 记录留痕，返回明确文案。"""
    maker, called = _maker
    conn = _connector_row()
    action = _action_row(conn.id, danger="write")
    await _seed(maker, [conn, action])

    result = await _call_connector_action(
        str(conn.id), action.code, params={"thing_name": "台灯"}
    )

    assert called == []  # 绝无真实外呼
    assert "拒绝执行" in result and "独立对话不开放写外部系统" in result
    denied = await _denied_calls(maker)
    assert len(denied) == 1
    assert denied[0].action_code == action.code
    assert "独立" in (denied[0].error or "")
    # 审计留痕（审计是硬需求点，非仅调用记录）
    audits = await _denied_audits(maker)
    assert len(audits) == 1 and audits[0].status == "denied"
    assert str(audits[0].resource_id) == str(denied[0].id)


async def test_agent_call_write_action_workflow_without_grant_denied(_maker):
    """write + workflow 归属但无 grant → executor 闸即拒：不外呼落 denied。"""
    maker, called = _maker
    wf = _workflow_row()
    conn = _connector_row()
    action = _action_row(conn.id, danger="write")
    await _seed(maker, [wf, conn, action])
    token = connector_subject_var.set(wf.id)
    try:
        result = await _call_connector_action(
            str(conn.id), action.code, params={"thing_name": "台灯"}
        )
    finally:
        connector_subject_var.reset(token)

    assert called == []
    assert "未获流程授权" in result
    denied = await _denied_calls(maker)
    assert len(denied) == 1 and denied[0].workflow_id == wf.id
    # executor 拒绝面审计留痕同款校验
    audits = await _denied_audits(maker)
    assert len(audits) == 1 and audits[0].status == "denied"


async def test_agent_call_write_action_workflow_with_grant_runs(_maker):
    """write + workflow 归属 + 已有 grant(max_danger=write) → 闸放行真实外呼一次。"""
    maker, called = _maker
    wf = _workflow_row()
    conn = _connector_row()
    action = _action_row(conn.id, danger="write")
    await _seed(maker, [wf, conn, action])
    await _seed(
        maker,
        [
            ConnectorActionGrant(
                workflow_id=wf.id,
                connector_id=conn.id,
                action_code=action.code,
                max_danger="write",
            )
        ],
    )
    token = connector_subject_var.set(wf.id)
    try:
        result = await _call_connector_action(
            str(conn.id), action.code, params={"thing_name": "台灯"}
        )
    finally:
        connector_subject_var.reset(token)

    assert called == [1]
    assert "ok" in result
    async with maker() as db:
        calls = list((await db.execute(select(ConnectorCall))).scalars().all())
    assert len(calls) == 1 and calls[0].status == "success"
    assert calls[0].workflow_id == wf.id


# ── react_agent 注入窗口 ─────────────────────────────────────


async def test_react_agent_invoke_injects_connector_subject(_maker):
    """react_agent._invoke_tool 在调用窗口置位 connector_subject_var → 闸可见归属。"""
    maker, called = _maker
    wf = _workflow_row()
    conn = _connector_row()
    action = _action_row(conn.id, danger="write")
    await _seed(maker, [wf, conn, action])
    await _seed(
        maker,
        [
            ConnectorActionGrant(
                workflow_id=wf.id,
                connector_id=conn.id,
                action_code=action.code,
                max_danger="write",
            )
        ],
    )

    agent = ReActAgent(allowed_tools=["call_connector_action"])
    args = {
        "connector_id": str(conn.id),
        "action_code": action.code,
        "params": {"thing_name": "台灯"},
    }
    result = await agent._invoke_tool(
        "call_connector_action",
        args,
        retrieval_subject=None,
        connector_subject=wf.id,
    )

    assert called == [1]  # 注入窗口生效：write 动作因命中 grant 放行外呼
    assert "ok" in result
    # 窗口关闭后变量回落 None（无跨调用污染）
    assert connector_subject_var.get() is None
