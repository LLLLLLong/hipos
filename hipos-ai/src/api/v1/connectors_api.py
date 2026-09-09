"""连接器管理 API —— 外部系统集成底座（同步调用 + 异步回调）。

GET    /api/v1/connectors                → 分页列出连接器
POST   /api/v1/connectors                → 创建连接器
GET    /api/v1/connectors/{id}           → 连接器详情
PUT    /api/v1/connectors/{id}           → 更新连接器
DELETE /api/v1/connectors/{id}           → 删除连接器
POST   /api/v1/connectors/{id}/test      → 测试连接（GET 探测 base_url，写操作，不落调用记录）
GET    /api/v1/connectors/{id}/calls     → 连接器调用历史（分页）
POST   /api/v1/connectors/callback/{id}  → 外部系统异步回调（公开，token 验证）
GET    /api/v1/connectors/calls/{id}     → 查询单条调用状态（轮询）
POST   /api/v1/connectors/calls/{id}/retry → 重试失败调用（仅 failed，就地回写原记录）
GET    /api/v1/connectors/failures/ledger → 失败对账分组计数（按连接器+动作，跨连接器）
GET    /api/v1/connectors/failures/calls  → 跨连接器失败调用明细（分页，可连接器/动作过滤）
POST   /api/v1/connectors/calls/batch-retry → 批量重试失败调用（顺序逐条，单条失败不中断）
GET    /api/v1/connectors/denials/ledger → 被拒对账分组计数（按连接器+动作）
GET    /api/v1/connectors/denials/calls  → 跨连接器被拒调用明细（分页，可过滤）
POST   /api/v1/connectors/calls/{id}/denied-replay → 授权被拒调用并重放（upsert grant）
GET    /api/v1/connectors/anomalies/calls → 调用异常台账（失败+被拒合并分页，行内以状态区分处置）
"""

import asyncio
import logging
import secrets
import time
import uuid
from datetime import datetime
from typing import Any, NoReturn

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.workflow_executor import _connector_headers
from src.api.deps import get_current_user, require_permission
from src.core.audit import log_audit
from src.core.net import validate_url
from src.core.pagination import paginate
from src.crud.connector_repository import (
    ConnectorCallRepository,
    ConnectorRepository,
)
from src.infra.database import AsyncSessionLocal, get_db
from src.models.connector import ConnectorCall
from src.models.ticket import Ticket
from src.models.user import User
from src.schemas.connector import CallbackRequest, ConnectorCreate, ConnectorUpdate
from src.services import connector_service as cs
from src.services.workflow_trigger_service import fire_trigger

router = APIRouter(prefix="/connectors", tags=["connectors"])
_AUTH = Depends(get_current_user)

logger = logging.getLogger(__name__)


async def _check_base_url(base_url: str) -> None:
    """校验 base_url（SSRF 防护）：仅允许公网 http/https，违者 400 固定消息。"""
    try:
        await asyncio.to_thread(validate_url, base_url)
    except ValueError as exc:
        logger.warning("连接器 base_url 校验失败 %s: %s", base_url, exc)
        raise HTTPException(status_code=400, detail="仅支持公网 http/https 地址") from None


def _not_found(identifier: str) -> NoReturn:
    """抛出连接器不存在的 404 异常（统一 404 入口）。"""
    raise HTTPException(status_code=404, detail=f"连接器 '{identifier}' 不存在")


def _call_not_found() -> NoReturn:
    """抛出连接器调用记录不存在的 404 异常。"""
    raise HTTPException(status_code=404, detail="调用不存在")


class BatchRetryRequest(BaseModel):
    """批量重试请求体：1~100 条失败调用 id（重复 id 服务端去重只试一次）。"""

    call_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


def _call_failure_item(call: ConnectorCall, connector_name: str) -> dict[str, Any]:
    """失败明细序列化：to_dict 基础上补连接器名与动作 code（跨连接器对账视图展示）。"""
    item = ConnectorCallRepository.to_dict(call)
    item["connector_name"] = connector_name
    item["action_code"] = call.action_code or ""
    return item


async def _resolve_ticket_after_callback(ticket_no: str) -> None:
    """回调成功后回写工单 resolved 并触发回访关闭事件源（独立会话，失败只记日志）。

    幂等守卫：工单已是终态（resolved/closed）则跳过，防并发/重复回调重复触发事件源。
    """
    try:
        async with AsyncSessionLocal() as db:
            ticket = (
                await db.execute(select(Ticket).where(Ticket.ticket_no == ticket_no))
            ).scalar_one_or_none()
            if not ticket:
                logger.warning("回调工单不存在，跳过回写: %s", ticket_no)
                return
            if ticket.status in ("resolved", "closed"):
                logger.info("工单已终态，跳过重复回写: %s", ticket_no)
                return
            ticket.status = "resolved"
            ticket.resolved_at = datetime.now()
            await db.flush()
            await db.commit()
            logger.info("回调回写工单状态: %s → resolved", ticket_no)
    except Exception:
        logger.exception("回调回写工单状态失败: %s", ticket_no)
        return
    fire_trigger("ticket_status", "resolved", {"ticket_no": ticket_no})


@router.get("")
async def list_connectors(
    keyword: str | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors — 分页列出连接器（keyword 模糊匹配 code/name/description）。"""
    repo = ConnectorRepository(db)
    items, total = await repo.list_all(page, page_size, keyword=keyword)
    return paginate([repo.to_dict(c) for c in items], total, page, page_size)


@router.post("", status_code=201)
async def create_connector(
    data: ConnectorCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /api/v1/connectors — 创建连接器。"""
    await _check_base_url(data.base_url)
    repo = ConnectorRepository(db)
    if await repo.get_by_name(data.name):
        raise HTTPException(status_code=409, detail="连接器名称已存在")
    created = await repo.create(data.model_dump())
    await log_audit(
        db,
        user_id=user.id,
        action="connector_create",
        resource="connector",
        resource_id=str(created.id),
        detail=f"创建连接器 {data.name}",
    )
    return repo.to_dict(created)


@router.get("/{connector_id}")
async def get_connector(
    connector_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/{id} — 连接器详情。"""
    connector = await ConnectorRepository(db).get_by_id(connector_id)
    if not connector:
        _not_found(str(connector_id))
    return ConnectorRepository.to_dict(connector)


@router.put("/{connector_id}")
async def update_connector(
    connector_id: uuid.UUID,
    data: ConnectorUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """PUT /api/v1/connectors/{id} — 更新连接器。"""
    if data.base_url is not None:
        await _check_base_url(data.base_url)
    repo = ConnectorRepository(db)
    if data.name is not None:
        existing = await repo.get_by_name(data.name)
        if existing and existing.id != connector_id:
            raise HTTPException(status_code=409, detail="连接器名称已存在")
    payload = data.model_dump(exclude_unset=True)
    # 凭据保留守卫：auth_config 为读回显的占位（{hidden:True}）或空 dict（编辑留空）时
    # 跳过覆盖、保留 DB 原密钥——防"改描述/URL 顺带把凭据抹掉"；传入真值才覆写。
    if payload.get("auth_config") in ({}, {"hidden": True}):
        payload.pop("auth_config", None)
    connector = await repo.update(connector_id, payload)
    if not connector:
        _not_found(str(connector_id))
    await log_audit(
        db,
        user_id=user.id,
        action="connector_update",
        resource="connector",
        resource_id=str(connector_id),
        detail=f"更新连接器 {connector.name}",
    )
    return repo.to_dict(connector)


@router.delete("/{connector_id}")
async def delete_connector(
    connector_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """DELETE /api/v1/connectors/{id} — 删除连接器。"""
    if not await ConnectorRepository(db).delete(connector_id):
        _not_found(str(connector_id))
    await log_audit(
        db,
        user_id=user.id,
        action="connector_delete",
        resource="connector",
        resource_id=str(connector_id),
        detail="删除连接器",
    )
    return {"deleted": True, "id": str(connector_id)}


@router.post("/{connector_id}/test")
async def test_connector(
    connector_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /api/v1/connectors/{id}/test — 测试连接：按真实凭据构造头，GET 探测 base_url。

    测试是操作型写（权限 connector:write）；不落 ConnectorCall 记录、不写 audit。
    返回结构化结果：任何 HTTP 响应（含 4xx/5xx）视为连通；仅超时/连接异常置 ok=false，
    error 为固定文案，细节走 logger 不泄露给客户端。
    """
    connector = await ConnectorRepository(db).get_by_id(connector_id)
    if not connector:
        _not_found(str(connector_id))
    url = connector.base_url or ""
    await _check_base_url(url)  # SSRF 校验（复用创建/更新的公网地址白名单）
    headers = _connector_headers(connector.auth_type or "", connector.auth_config or {})
    start = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(url, headers=headers)
    except httpx.TimeoutException:
        duration_ms = int((time.monotonic() - start) * 1000)
        logger.warning("连接器测试超时 %s", url, exc_info=True)
        return {
            "ok": False,
            "http_status": None,
            "duration_ms": duration_ms,
            "error": "连接超时，请检查目标地址可达性",
        }
    except httpx.RequestError:
        duration_ms = int((time.monotonic() - start) * 1000)
        logger.warning("连接器测试失败（目标不可达） %s", url, exc_info=True)
        return {
            "ok": False,
            "http_status": None,
            "duration_ms": duration_ms,
            "error": "无法连接到目标地址",
        }
    duration_ms = int((time.monotonic() - start) * 1000)
    return {"ok": True, "http_status": resp.status_code, "duration_ms": duration_ms, "error": ""}


# 路由顺序注意：以下两个字面路径必须先于 /{connector_id}/calls 与 /calls/{call_id} 注册——
# FastAPI 按注册顺序匹配，否则 /failures/calls 会被当 {connector_id}="failures" 命中后 422。
@router.get("/failures/ledger")
async def connector_failure_ledger(
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/failures/ledger — 失败对账分组计数（按连接器+动作，跨连接器）。

    只聚合可重试失败（action_code 非空）；计数倒序。失败明细由
    /connectors/failures/calls 钻取（含具体错误）。
    """
    items = await ConnectorCallRepository(db).failure_ledger()
    return {"items": items, "total": len(items)}


@router.get("/failures/calls")
async def list_failed_connector_calls(
    connector_id: uuid.UUID | None = Query(default=None),
    action_code: str | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/failures/calls — 失败台账明细（跨连接器，可过滤）。

    全量失败明细；connector_id/action_code 可选过滤（对账分组 drill-down 用）。
    """
    repo = ConnectorCallRepository(db)
    rows, total = await repo.list_failed(connector_id, action_code, page, page_size)
    items = [_call_failure_item(call, name) for call, name in rows]
    return paginate(items, total, page, page_size)


@router.get("/denials/ledger")
async def connector_denial_ledger(
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/denials/ledger — 被拒对账分组计数（按连接器+动作）。

    只聚合 denied 调用（写/破坏性动作未获授权被拒，非外呼失败，不走失败重试）。
    分组按连接器+动作计数倒序；明细由 /connectors/denials/calls 钻取后逐条授权重放。
    """
    items = await ConnectorCallRepository(db).denial_ledger()
    return {"items": items, "total": len(items)}


@router.get("/denials/calls")
async def list_denied_connector_calls(
    connector_id: uuid.UUID | None = Query(default=None),
    action_code: str | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/denials/calls — 被拒调用明细（跨连接器，可过滤）。

    connector_id/action_code 可选过滤（对账分组 drill-down）；每条含流程/执行归因与
    固定 error，前端据此选「授权并重放」补 grant 后重跑。
    """
    repo = ConnectorCallRepository(db)
    rows, total = await repo.list_denied(connector_id, action_code, page, page_size)
    items = [_call_failure_item(call, name) for call, name in rows]
    return paginate(items, total, page, page_size)


@router.get("/anomalies/calls")
async def list_anomaly_connector_calls(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/anomalies/calls — 调用异常台账（失败+被拒合并，分页）。

    按时间倒序列出 status ∈ {failed, denied} 的全部异常调用，行内以 status 区分：
    failed 可勾选批量重试（/calls/batch-retry）；denied 是未获授权未外呼的记录，
    走「授权并重放」（/calls/{call_id}/denied-replay）。序列化含 status 字段供前端区分。
    """
    repo = ConnectorCallRepository(db)
    rows, total = await repo.list_anomalies(page, page_size)
    items = [_call_failure_item(call, name) for call, name in rows]
    return paginate(items, total, page, page_size)


@router.get("/{connector_id}/calls")
async def list_connector_calls(
    connector_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/{id}/calls — 连接器调用历史（分页）。"""
    if not await ConnectorRepository(db).get_by_id(connector_id):
        _not_found(str(connector_id))
    repo = ConnectorCallRepository(db)
    items, total = await repo.list_by_connector(connector_id, page, page_size)
    return paginate([repo.to_dict(c) for c in items], total, page, page_size)


@router.post("/callback/{call_id}")
async def connector_callback(
    call_id: uuid.UUID,
    data: CallbackRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """POST /api/v1/connectors/callback/{call_id} — 外部系统异步回调（token 验证）。"""
    repo = ConnectorCallRepository(db)
    call = await repo.get_by_id(call_id)
    if not call:
        _call_not_found()
    if not call.callback_token or not secrets.compare_digest(
        call.callback_token.encode("utf-8"), data.callback_token.encode("utf-8")
    ):
        raise HTTPException(status_code=403, detail="回调 token 无效")
    # 回调仅一次：已成功过的调用拒绝再次回写（防重复触发工单回访流程）。
    # 保留 pending→failed→success 重试语义：失败不影响工单，后续成功仍可回写。
    if call.status == "success":
        return {"call_id": str(call_id), "status": call.status}
    call.status = data.status
    call.response_payload = {"result": data.result} if isinstance(data.result, str) else data.result
    await db.commit()
    # HITL 闭环：回调成功且有关联工单 → 回写工单 resolved + 触发回访关闭事件源
    if call.ticket_no and data.status == "success":
        await _resolve_ticket_after_callback(call.ticket_no)
    return {"call_id": str(call_id), "status": call.status}


@router.get("/calls/{call_id}")
async def get_connector_call(
    call_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/calls/{call_id} — 查询单条调用状态（轮询）。"""
    call = await ConnectorCallRepository(db).get_by_id(call_id)
    if not call:
        _call_not_found()
    return ConnectorCallRepository.to_dict(call)


@router.post("/calls/{call_id}/retry")
async def retry_connector_call(
    call_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /api/v1/connectors/calls/{call_id}/retry — 重试失败调用。

    仅 status=failed 可重试（success/pending → 409）；幂等动作复用原幂等键，
    成功结果就地回写该记录。就地回写会覆盖失败证据（error/http/duration），
    故 audit 先快照前状态留存；业务编排在 connector_service，本端点只做权限与错误映射。
    """
    # 快照前失败证据：就地回写后原 error/http/耗时被覆盖，audit 前先读留痕
    prev = await ConnectorCallRepository(db).get_by_id(call_id)
    if prev is None:
        _call_not_found()
    try:
        result = await cs.retry_connector_call(call_id)
    except cs.ConnectorRetryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    prev_error = prev.error or "-"
    prev_http = prev.http_status if prev.http_status is not None else "-"
    prev_ms = prev.duration_ms or 0
    await log_audit(
        db,
        user_id=user.id,
        action="connector_call_retry",
        resource="connector",
        resource_id=str(call_id),
        detail=(
            f"重试失败调用：前 error={prev_error}/http={prev_http}"
            f"/duration={prev_ms} → {result.get('status')}"
        ),
    )
    return result


@router.post("/calls/batch-retry")
async def batch_retry_connector_calls(
    data: BatchRetryRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /api/v1/connectors/calls/batch-retry — 批量重试失败调用。

    顺序逐条复用单条 retry 编排（幂等键复用、就地回写）；单条失败不中断整批，
    返回逐条结果与 succeeded/failed/total 汇总（全成败语义，由前端确认闸后调用）。
    """
    result = await cs.batch_retry_connector_calls(list(data.call_ids))
    await log_audit(
        db,
        user_id=user.id,
        action="connector_call_batch_retry",
        resource="connector",
        resource_id="-",
        detail=f"批量重试 {result['total']} 条：成功 {result['succeeded']}"
        f" / 失败 {result['failed']}",
    )
    return result


@router.post("/calls/{call_id}/denied-replay")
async def replay_denied_connector_call(
    call_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /api/v1/connectors/calls/{call_id}/denied-replay — 授权被拒调用并重放。

    仅 status=denied（写/破坏性动作未获授权被拒）可操作；为 (workflow, connector,
    action) upsert 授权（max_danger=动作分级）后以重试路径重跑同一请求——授权记录持久
    生效，后续同流程再触发该动作直接放行。grant 创建审计在 connector_service 内完成。
    """
    try:
        return await cs.replay_denied_connector_call(call_id, user_id=user.id)
    except cs.ConnectorRetryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
