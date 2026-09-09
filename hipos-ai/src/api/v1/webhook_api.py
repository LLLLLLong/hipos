"""Webhook 机制 —— 配置存 DB，支持注册/列出/删除/测试。

POST   /api/v1/webhooks              → 注册 webhook
GET    /api/v1/webhooks              → 列出已注册的 webhook
DELETE /api/v1/webhooks/{id}         → 删除 webhook
POST   /api/v1/webhooks/{id}/test   → 手动触发测试事件
GET    /api/v1/webhooks/events      → 支持的事件类型
"""

import ipaddress
import logging
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.infra.database import get_db
from src.models.user import User
from src.models.webhook import Webhook
from src.schemas.webhook import WebhookCreate

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

_MAX_WEBHOOKS_PER_USER = 20
_events = [
    "chat.completed",
    "chat.stream_started",
    "agent.completed",
    "agent.tool_called",
    "document.uploaded",
    "conversation.created",
]


def _is_blocked_host(url: str) -> bool:
    """URL 指向环回/私网/链路本地/组播/云元数据地址时返回 True（防 SSRF）。

    仅静态校验 host 字面量（localhost 与 IP 地址）；域名字面量无法静态
    判定，交由 HTTP 层超时与目标服务自行防护。
    """
    host = urlparse(url).hostname
    if not host:
        return True
    if host.lower() == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return (ip.is_loopback or ip.is_private or ip.is_link_local
            or ip.is_multicast or ip.is_unspecified or ip.is_reserved)


def _to_api(w: Webhook) -> dict[str, Any]:
    """Webhook ORM → API 响应字典（不返回 secret 签名密钥）。"""
    return {"id": str(w.id), "url": w.url, "events": list(w.events or []),
            "description": w.description or "", "active": w.active}


async def _get_owned(
    db: AsyncSession, webhook_id: uuid.UUID, user_id: uuid.UUID
) -> Webhook | None:
    """按 id 查询且校验归属（他人 Webhook 视为不存在）。"""
    result = await db.execute(
        select(Webhook).where(Webhook.id == webhook_id, Webhook.user_id == user_id)
    )
    return result.scalar_one_or_none()


@router.get("/events")
async def list_event_types() -> dict[str, Any]:
    """[GET /api/v1/webhooks/events] 列出所有支持的 Webhook 事件类型（固定枚举）。"""
    return {"events": _events, "total": len(_events)}


@router.get("")
async def list_webhooks(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """[GET /api/v1/webhooks] 列出当前用户已注册的 Webhook（按 user_id 隔离）。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户。

    Returns:
        dict: {"webhooks": [...], "total"}，仅含当前用户的 webhook。
    """
    result = await db.execute(
        select(Webhook)
        .where(Webhook.user_id == user.id)
        .order_by(Webhook.created_at.desc())
    )
    webhooks = list(result.scalars().all())
    return {"webhooks": [_to_api(w) for w in webhooks], "total": len(webhooks)}


@router.post("", status_code=201)
async def create_webhook(
    data: WebhookCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """[POST /api/v1/webhooks] 注册新的 Webhook。

    Args:
        data: Webhook 注册数据，含 url（必填）、events、secret、description。
        db: 数据库异步会话。
        user: 当前登录用户。

    Raises:
        HTTPException: 事件类型无效 / 指向内网 / 超过数量上限时返回 400。

    Returns:
        dict: 创建后的 Webhook 数据（不含 secret）。
    """
    invalid = [e for e in data.events if e not in _events]
    if invalid:
        raise HTTPException(status_code=400, detail=f"无效事件类型: {', '.join(invalid)}")
    if _is_blocked_host(data.url):
        raise HTTPException(status_code=400, detail="不允许指向内网/环回/云元数据地址")
    count = (await db.execute(
        select(func.count(Webhook.id)).where(Webhook.user_id == user.id)
    )).scalar() or 0
    if count >= _MAX_WEBHOOKS_PER_USER:
        raise HTTPException(
            status_code=400,
            detail=f"每个用户最多注册 {_MAX_WEBHOOKS_PER_USER} 个 Webhook",
        )
    webhook = Webhook(
        user_id=user.id,
        url=data.url,
        events=data.events,
        secret=data.secret,
        description=data.description,
    )
    db.add(webhook)
    await db.flush()
    return _to_api(webhook)


@router.delete("/{webhook_id}", status_code=204)
async def delete_webhook(
    webhook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    """[DELETE /api/v1/webhooks/{webhook_id}] 删除指定 Webhook（仅限自己创建的）。

    Args:
        webhook_id: Webhook 唯一标识。
        db: 数据库异步会话。
        user: 当前登录用户。

    Raises:
        HTTPException: Webhook 不存在或不属于当前用户时返回 404。
    """
    webhook = await _get_owned(db, webhook_id, user.id)
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook 不存在")
    await db.delete(webhook)
    await db.flush()


@router.post("/{webhook_id}/test")
async def test_webhook(
    webhook_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """[POST /api/v1/webhooks/{webhook_id}/test] 向指定 Webhook 发送测试事件。

    Args:
        webhook_id: Webhook 唯一标识。
        db: 数据库异步会话。
        user: 当前登录用户。

    Returns:
        dict: 包含目标 URL 的 HTTP 状态码和响应内容（截断至 200 字符）。

    Raises:
        HTTPException: Webhook 不存在时返回 404，指向内网时返回 400，
            调用失败时返回 502（固定消息，不泄露内部异常）。
    """
    webhook = await _get_owned(db, webhook_id, user.id)
    if not webhook:
        raise HTTPException(status_code=404, detail="Webhook 不存在")
    if _is_blocked_host(webhook.url):
        raise HTTPException(status_code=400, detail="不允许指向内网/环回/云元数据地址")

    test_payload = {
        "event": "webhook.test",
        "data": {"message": "这是一个测试事件",
                 "timestamp": datetime.now(timezone.utc).isoformat()},
    }

    try:
        async with httpx.AsyncClient(timeout=10) as c:
            headers: dict[str, Any] = {"Content-Type": "application/json"}
            if webhook.secret:
                headers["X-Webhook-Secret"] = webhook.secret
            resp = await c.post(webhook.url, json=test_payload, headers=headers)
            return {"status": resp.status_code, "response": resp.text[:200]}
    except httpx.HTTPError:
        logger.exception("Webhook 测试调用失败: %s", webhook.url)
        raise HTTPException(
            status_code=502,
            detail="Webhook 调用失败，请检查目标地址是否可达",
        ) from None
