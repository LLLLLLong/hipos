"""通知中心 API —— 基于审计日志展示最近操作。

GET  /api/v1/notifications          → 通知列表（分页 + 未读计数）
POST /api/v1/notifications/{id}/read → 标记已读
POST /api/v1/notifications/read-all  → 全部标记已读
"""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.core.pagination import paginate
from src.infra.database import get_db
from src.models.audit_log import AuditLog
from src.models.user import User

router = APIRouter(prefix="/notifications", tags=["notifications"])

_ACTIONS = {"login": "登录", "logout": "登出", "register": "注册", "create": "创建",
            "update": "修改", "delete": "删除", "api_call": "API 调用",
            "upload": "上传", "access_denied": "拒绝访问", "guardrail_block": "检测"}
_CATEGORY = {"login": "系统", "logout": "系统", "register": "系统", "create": "系统",
             "update": "系统", "delete": "系统", "api_call": "任务", "upload": "任务",
             "access_denied": "安全", "guardrail_block": "安全"}
_read: dict[str, set[str]] = {}


@router.get("")
async def list_notifications(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user),

                              page: int = Query(1, ge=1),
                              page_size: int = Query(20, ge=1, le=50)) -> dict[str, Any]:
    """GET /api/v1/notifications → 通知列表（基于审计日志），分页 + 未读计数。
    仅展示当前用户自己的操作（按 user_id 隔离）。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户（需登录）。
        page: 页码，默认 1。
        page_size: 每页条数，默认 20，范围 1-50。

    Returns:
        dict: {"items", "total", "page", "page_size", "total_pages", "unread", "all_unread"}。
    """
    stmt = select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.created_at.desc())
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    logs = (await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))).scalars().all()

    items, unread = [], 0
    for r in logs:
        nid = str(r.id)
        is_read = nid in _read.get(str(user.id), set())
        if not is_read:
            unread += 1
        items.append({"id": nid, "category": _CATEGORY.get(r.action or "", "系统"),
                       "action": r.action or "",
                       "action_label": _ACTIONS.get(r.action or "", r.action or ""),
                       "resource": r.resource or "", "detail": r.detail or "",
                       "status": r.status or "",
                       "time": r.created_at.strftime("%H:%M") if r.created_at else "",
                       "date": r.created_at.strftime("%Y-%m-%d") if r.created_at else "",
                       "read": is_read, "user_id": str(r.user_id)[:8] if r.user_id else "系统"})
    return {**paginate(items, total, page, page_size),
            "unread": unread, "all_unread": total - len(_read.get(str(user.id), set()))}


@router.post("/{notify_id}/read")
async def mark_read(notify_id: str,
                    _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/notifications/{notify_id}/read → 标记单条通知为已读。需登录。
    已读状态按用户隔离存储（进程内 per-user 集合）。

    Args:
        notify_id: 通知 ID（字符串形式）。
        _user: 当前登录用户（必须认证）。

    Returns:
        dict: {"read": True, "id": notify_id}。
    """
    _read.setdefault(str(_user.id), set()).add(notify_id)
    return {"read": True, "id": notify_id}


@router.post("/read-all")
async def mark_all_read(
    db: AsyncSession = Depends(get_db), _user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """POST /api/v1/notifications/read-all → 全部标记已读（当前用户最近 500 条
    审计日志）。需登录。

    仅收集当前用户自己的最近 500 条日志 ID 加入已读集合。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（必须认证）。

    Returns:
        dict: {"read_all": True, "count": 已读数}。
    """
    logs = (await db.execute(
        select(AuditLog.id).where(AuditLog.user_id == _user.id)
        .order_by(AuditLog.created_at.desc()).limit(500)
    )).all()
    user_read = _read.setdefault(str(_user.id), set())
    for (lid,) in logs:
        user_read.add(str(lid))
    return {"read_all": True, "count": len(user_read)}
