"""假外部系统 mock API —— 模拟物流/订单/工单三个外部系统，供客服工单工作流演示。

本模块模拟的是「外部系统」，被 tickets_api 同步、预置 connector（auth_type=none）
等内部服务匿名调用；端点统一保持匿名可访问（get_optional_user），不属于受保护资源。

GET  /api/v1/mock/orders/{order_no}           → 假订单查询（固定数据）
GET  /api/v1/mock/logistics/{tracking_no}     → 假物流查询（固定数据）
POST /api/v1/mock/tickets                     → 假工单系统开单
POST /api/v1/mock/tickets/{ticket_no}/assign  → 假工单系统转人工
GET  /api/v1/mock/tickets/{ticket_no}         → 假工单系统查询工单状态
POST /api/v1/mock/tickets/{ticket_no}/status  → 假工单系统更新工单状态
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from src.api.deps import get_optional_user
from src.models.user import User
from src.schemas.mock import TicketCreate, TicketStatusUpdate

router = APIRouter(prefix="/mock", tags=["mock"])
_AUTH = Depends(get_optional_user)


# 固定假订单数据（ORD-2026002 金额 800 用于触发高金额转人工）
_ORDERS = {
    "ORD-2026001": {
        "order_no": "ORD-2026001",
        "amount": 99.0,
        "status": "已签收",
        "created_at": "2026-08-01 10:00:00",
        "items": [{"name": "无线鼠标", "quantity": 1, "price": 99.0}],
    },
    "ORD-2026002": {
        "order_no": "ORD-2026002",
        "amount": 800.0,
        "status": "待发货",
        "created_at": "2026-08-10 14:30:00",
        "items": [{"name": "机械键盘", "quantity": 1, "price": 800.0}],
    },
    "ORD-2026003": {
        "order_no": "ORD-2026003",
        "amount": 158.0,
        "status": "运输中",
        "created_at": "2026-08-12 09:15:00",
        "items": [{"name": "蓝牙耳机", "quantity": 1, "price": 158.0}],
    },
    "ORD-2026004": {
        "order_no": "ORD-2026004",
        "amount": 399.0,
        "status": "待发货",
        "created_at": "2026-08-14 16:20:00",
        "items": [{"name": "蓝牙音箱", "quantity": 1, "price": 399.0}],
    },
}

# 固定假物流数据
_LOGISTICS = {
    "SF-123456": {
        "tracking_no": "SF-123456",
        "status": "运输中",
        "current_node": "武汉转运中心",
        "estimated_delivery": "2026-08-18",
        "history": [
            {"time": "2026-08-13 08:00", "node": "已揽收"},
            {"time": "2026-08-14 20:00", "node": "到达武汉转运中心"},
        ],
    },
    "SF-654321": {
        "tracking_no": "SF-654321",
        "status": "已签收",
        "current_node": "用户签收",
        "estimated_delivery": "2026-08-12",
        "history": [
            {"time": "2026-08-10 09:00", "node": "已揽收"},
            {"time": "2026-08-12 11:00", "node": "已签收"},
        ],
    },
}


def _not_found(kind: str, identifier: str) -> None:
    """抛出假数据条目不存在的 404 异常（kind 为资源中文名，如「订单」）。"""
    raise HTTPException(status_code=404, detail=f"{kind} '{identifier}' 不存在")


# 模块级内存存储：ticket_no → status（开单写入，查询/更新读取）
_TICKET_STORE: dict[str, str] = {}


@router.get("/orders/{order_no}")
async def get_order(order_no: str, _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/mock/orders/{order_no} — 假订单查询。"""
    if order_no not in _ORDERS:
        _not_found("订单", order_no)
    return _ORDERS[order_no]


@router.get("/logistics/{tracking_no}")
async def get_logistics(tracking_no: str, _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/mock/logistics/{tracking_no} — 假物流查询。"""
    if tracking_no not in _LOGISTICS:
        _not_found("物流单", tracking_no)
    return _LOGISTICS[tracking_no]


@router.post("/tickets", status_code=201)
async def create_ticket(data: TicketCreate, _user: User | None = _AUTH) -> dict[str, str]:
    """POST /api/v1/mock/tickets — 假工单系统开单（模拟外部系统，匿名可调）。"""
    ticket_no = f"TK-{uuid.uuid4().hex[:8].upper()}"
    _TICKET_STORE[ticket_no] = "open"
    return {"ticket_no": ticket_no, "status": "open"}


@router.get("/tickets/{ticket_no}")
async def get_ticket(ticket_no: str, _user: User | None = _AUTH) -> dict[str, str | None]:
    """GET /api/v1/mock/tickets/{ticket_no} — 假工单系统查询工单状态。"""
    status = _TICKET_STORE.get(ticket_no)
    if status is None:
        _not_found("工单", ticket_no)
    return {"ticket_no": ticket_no, "status": status}


@router.post("/tickets/{ticket_no}/status")
async def update_ticket_status(ticket_no: str, data: TicketStatusUpdate,
                               _user: User | None = _AUTH) -> dict[str, str]:
    """POST /api/v1/mock/tickets/{ticket_no}/status — 假工单系统更新工单状态（匿名可调）。"""
    if ticket_no not in _TICKET_STORE:
        _not_found("工单", ticket_no)
    _TICKET_STORE[ticket_no] = data.status
    return {"ticket_no": ticket_no, "status": data.status}


@router.post("/tickets/{ticket_no}/assign")
async def assign_ticket(ticket_no: str, _user: User | None = _AUTH) -> dict[str, str]:
    """POST /api/v1/mock/tickets/{ticket_no}/assign — 假工单系统转人工（匿名可调）。"""
    if ticket_no not in _TICKET_STORE:
        _not_found("工单", ticket_no)
    return {"ticket_no": ticket_no, "status": "pending_human", "assignee": "客服A"}
