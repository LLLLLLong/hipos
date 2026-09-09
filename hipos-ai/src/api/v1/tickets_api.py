"""工单 API —— 工单生命周期管理（本地 tickets 表为主，同步外部 mock 工单系统）。

POST /api/v1/tickets                    → 开单
GET  /api/v1/tickets/{ticket_no}        → 查询工单
PUT  /api/v1/tickets/{ticket_no}/status → 更新工单状态
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, NoReturn

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.infra.database import get_db
from src.models.ticket import Ticket
from src.models.user import User
from src.schemas.ticket import TicketCreate, TicketStatusUpdate
from src.services.workflow_trigger_service import fire_trigger

router = APIRouter(prefix="/tickets", tags=["tickets"])
logger = logging.getLogger(__name__)

# SLA 时限（小时）：开单未显式传截止时间时按优先级计算，未知优先级回退 8 小时
SLA_HOURS = {"urgent": 1, "high": 2, "medium": 8, "low": 24}

# 本地 tickets 表为唯一事实源；mock 工单系统仅供演示同步（best-effort，失败不阻断）。
# 地址与 seed.py 预置连接器 base_url 一致（同应用内模拟外部系统），沿用硬编码约定。
_MOCK_URL = "http://127.0.0.1:8500/api/v1/mock/tickets"


def _not_found(identifier: str) -> NoReturn:
    """抛出工单不存在的 404 异常（统一 404 入口）。"""
    raise HTTPException(status_code=404, detail=f"工单 '{identifier}' 不存在")


def _forbidden() -> NoReturn:
    """抛出越权操作工单的 403 异常（工单归属校验失败）。"""
    raise HTTPException(status_code=403, detail="无权操作该工单")


def _is_owned(ticket: Ticket, user_id: uuid.UUID) -> bool:
    """工单归属校验：user_id 为空视为不归属，禁止越权访问遗留/他人工单。"""
    return ticket.user_id is not None and bool(ticket.user_id == user_id)


def _assert_same_owner(ticket: Ticket, user_id: uuid.UUID) -> None:
    """幂等命中校验：键归属他人 → 409 冲突，不泄露他人工单数据。"""
    if not _is_owned(ticket, user_id):
        raise HTTPException(status_code=409, detail="该幂等键已被其他工单占用")


async def _get_ticket(db: AsyncSession, ticket_no: str) -> Ticket | None:
    """按工单号查工单，不存在返回 None。"""
    r = await db.execute(select(Ticket).where(Ticket.ticket_no == ticket_no))
    return r.scalar_one_or_none()


async def _get_by_idem(db: AsyncSession, key: str) -> Ticket | None:
    """按幂等键查工单：同 key 返回同一工单，用于开单幂等去重。"""
    r = await db.execute(select(Ticket).where(Ticket.idempotency_key == key))
    return r.scalar_one_or_none()


async def _update_status(
    db: AsyncSession, ticket_no: str, status: str
) -> Ticket | None:
    """更新工单状态并 flush；status 为 resolved/closed 时同时写 resolved_at。"""
    ticket = await _get_ticket(db, ticket_no)
    if not ticket:
        return None
    ticket.status = status
    if status in ("resolved", "closed"):
        ticket.resolved_at = datetime.now()
    await db.flush()
    return ticket


def _ticket_to_dict(ticket: Ticket) -> dict[str, Any]:
    """序列化工单为 API 响应 dict。"""
    sla_deadline = ticket.sla_deadline.isoformat() if ticket.sla_deadline else None
    return {
        "id": str(ticket.id),
        "ticket_no": ticket.ticket_no,
        "subject": ticket.subject or "",
        "category": ticket.category or "",
        "priority": ticket.priority or "medium",
        "status": ticket.status or "new",
        "assignee": ticket.assignee or "",
        "external_ticket_no": ticket.external_ticket_no or "",
        "resolution": ticket.resolution or "",
        "sla_deadline": sla_deadline,
        "resolved_at": ticket.resolved_at.isoformat() if ticket.resolved_at else None,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else "",
        "updated_at": ticket.updated_at.isoformat() if ticket.updated_at else "",
    }


def _sla_deadline(priority: str) -> datetime:
    """按优先级计算 SLA 截止时间；未知优先级回退默认 8 小时。"""
    return datetime.now() + timedelta(hours=SLA_HOURS.get(priority, 8))


async def _sync_create(payload: dict[str, Any]) -> str:
    """开单同步外部 mock，返回外部工单号；失败返回空串（本地为准，不阻断）。"""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(_MOCK_URL, json=payload)
            return str((resp.json() or {}).get("ticket_no", ""))
    except Exception:
        logger.warning("外部工单系统开单同步失败", exc_info=True)
        return ""


async def _sync_update(external_no: str, status: str) -> None:
    """状态变更同步外部 mock（best-effort，失败不阻断）。"""
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                f"{_MOCK_URL}/{external_no}/status", json={"status": status}
            )
    except Exception:
        logger.warning(
            "外部工单状态同步失败 external_no=%s", external_no, exc_info=True
        )


@router.post("", status_code=201)
async def create_ticket(data: TicketCreate, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/tickets — 开单。同 key 重复开单返回同一工单。需登录。"""
    if data.idempotency_key:
        existing = await _get_by_idem(db, data.idempotency_key)
        if existing:
            _assert_same_owner(existing, user.id)
            return _ticket_to_dict(existing)
    create_data = {
        "subject": data.subject, "category": data.category,
        "priority": data.priority, "status": "new",
        "user_id": user.id,
        "sla_deadline": data.sla_deadline or _sla_deadline(data.priority),
    }
    if data.idempotency_key:
        create_data["idempotency_key"] = data.idempotency_key
    try:
        ticket = Ticket(**create_data)
        db.add(ticket)
        await db.flush()
    except IntegrityError:
        # 并发同 key：唯一索引兜底，回滚后重查返回已有工单（校验归属）
        if not data.idempotency_key:
            raise
        await db.rollback()
        existing = await _get_by_idem(db, data.idempotency_key)
        if existing:
            _assert_same_owner(existing, user.id)
            return _ticket_to_dict(existing)
        raise
    external_no = await _sync_create({
        "subject": data.subject, "category": data.category,
        "priority": data.priority, "user_info": data.user_info,
    })
    if external_no:
        ticket.external_ticket_no = external_no
    await db.flush()
    fire_trigger("ticket_status", "new", {"ticket_no": ticket.ticket_no})
    return _ticket_to_dict(ticket)


@router.get("/{ticket_no}")
async def get_ticket(ticket_no: str, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_user)) -> dict[str, Any]:
    """GET /api/v1/tickets/{ticket_no} — 查询工单（仅限本人工单）。"""
    ticket = await _get_ticket(db, ticket_no)
    if not ticket:
        _not_found(ticket_no)
    if not _is_owned(ticket, user.id):
        _forbidden()
    return _ticket_to_dict(ticket)


@router.put("/{ticket_no}/status")
async def update_status(
    ticket_no: str, data: TicketStatusUpdate, db: AsyncSession = Depends(get_db),
                        user: User = Depends(get_current_user)) -> dict[str, Any]:
    """PUT /api/v1/tickets/{ticket_no}/status — 更新本人工单状态。需登录。"""
    found = await _get_ticket(db, ticket_no)
    if not found:
        _not_found(ticket_no)
    if not _is_owned(found, user.id):
        _forbidden()
    ticket = await _update_status(db, ticket_no, data.status)
    if not ticket:
        _not_found(ticket_no)
    external_no = ticket.external_ticket_no
    await db.flush()
    fire_trigger("ticket_status", data.status, {"ticket_no": ticket_no})
    if external_no:
        await _sync_update(str(external_no), data.status)
    return _ticket_to_dict(ticket)
