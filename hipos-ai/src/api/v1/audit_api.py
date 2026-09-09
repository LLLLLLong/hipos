"""审计日志 API —— 日志列表、筛选、统计、导出、清除。全部端点仅 admin 可用。

GET  /api/v1/audit-logs          → 分页列表（支持筛选）
GET  /api/v1/audit-logs/stats    → 统计概览
GET  /api/v1/audit-logs/export   → 导出（JSON/CSV）
POST /api/v1/audit-logs/purge    → 清除日志
GET  /api/v1/audit-logs/purge/preview → 预检清除规则
"""

from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_admin_user
from src.core.pagination import paginate
from src.core.time_utils import start_of_today, utcnow
from src.infra.database import get_db
from src.models.audit_log import AuditLog
from src.models.user import User
from src.schemas.audit import PurgeRule

router = APIRouter(prefix="/audit-logs", tags=["audit"])
_ADMIN = Depends(get_admin_user)

_ACTIONS = {"login": "登录", "logout": "登出", "register": "注册", "create": "创建",
            "update": "修改", "delete": "删除", "api_call": "API 调用",
            "upload": "上传", "access_denied": "拒绝访问", "guardrail_block": "检测"}
_STATUS_MAP = {"info": "success", "warning": "denied", "critical": "error"}
_STATUS_REV = {"success": "info", "denied": "warning", "error": "critical"}
_STATUS_LABEL = {"success": "信息", "denied": "警告", "error": "严重"}

# ── 工具 ───────────────────────────────────────────────

def _days(key: str) -> int | None:
    """将时间范围键名转换为天数；"all"（全部时间）返回 None 表示无限制。

    Args:
        key: 时间范围标识（"today"、"7d"、"30d"、"90d"、"all"）。

    Returns:
        int | None: 对应的天数；"all" 返回 None，未知键默认 7 天。
    """
    return {"today": 1, "7d": 7, "30d": 30, "90d": 90, "all": None}.get(key, 7)


def _since(key: str) -> datetime | None:
    """将时间范围键名转换为过去某个时刻的 datetime。

    Args:
        key: 时间范围标识（"today"、"7d"、"30d"、"90d"、"all"）。

    Returns:
        datetime | None: 对应天数的过去时刻（UTC），None（"all"）表示无限制。
    """
    days = _days(key)
    return None if days is None else utcnow() - timedelta(days=days)


def _row(r: AuditLog) -> dict[str, Any]:
    """将 AuditLog ORM 对象转换为 API 响应字典（含中文标签）。

    Args:
        r: AuditLog ORM 实例。

    Returns:
        dict: 包含 id、time、date、user_id、action、severity 等字段的字典。
    """
    sev = _STATUS_REV.get(r.status or "", "info")
    return {"id": str(r.id), "time": r.created_at.strftime("%H:%M:%S") if r.created_at else "",
            "date": r.created_at.strftime("%Y-%m-%d") if r.created_at else "",
            "user_id": str(r.user_id) if r.user_id else None,
            "action": r.action or "", "action_label": _ACTIONS.get(r.action or "", r.action or ""),
            "resource": r.resource or "", "resource_id": r.resource_id,
            "detail": r.detail or "", "severity": sev,
            "severity_label": _STATUS_LABEL.get(r.status or "", "信息"),
            "ip_address": r.ip_address or "—", "user_agent": r.user_agent or "",
            "is_system": r.user_id is None}

# ── 列表 ──────────────────────────────────────────────

@router.get("")
async def list_audit_logs(
    page: int = Query(1, ge=1), page_size: int = Query(10, ge=1, le=100),
    action: str | None = Query(None, alias="action"),
    severity: str | None = Query(None, alias="severity"),
    time_range: str = Query("7d", alias="timeRange"),
    search: str | None = Query(None),
    db: AsyncSession = Depends(get_db), _user: User = _ADMIN,
) -> dict[str, Any]:
    """GET /api/v1/audit-logs — 分页查询审计日志列表（需 admin）。

    支持按操作类型、严重级别、时间范围筛选，以及按资源/详情模糊搜索。

    Args:
        page: 页码，从 1 开始。
        page_size: 每页条数（1-100）。
        action: 按操作类型筛选。
        severity: 按严重级别筛选（success/denied/error）。
        time_range: 时间范围（today/7d/30d/90d/all），默认 7d。
        search: 模糊搜索关键词（匹配 detail 和 resource 字段）。
        db: 数据库会话。
        _user: 当前管理员用户。

    Returns:
        dict: 包含 items、total、page、page_size、total_pages 的分页响应。
    """
    stmt = select(AuditLog)
    since = _since(time_range)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if severity:
        stmt = stmt.where(AuditLog.status == _STATUS_MAP.get(severity, severity))
    if search:
        p = f"%{search}%"
        stmt = stmt.where((AuditLog.detail.ilike(p)) | (AuditLog.resource.ilike(p)))

    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    rows = (await db.execute(
        stmt.order_by(AuditLog.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).scalars().all()
    return paginate([_row(r) for r in rows], total, page, page_size)

# ── 统计 ──────────────────────────────────────────────

@router.get("/stats")
async def audit_stats(time_range: str = Query("7d", alias="timeRange"),
                       db: AsyncSession = Depends(get_db), _user: User = _ADMIN) -> dict[str, Any]:
    """GET /api/v1/audit-logs/stats — 审计日志统计概览（需 admin）。

    Args:
        time_range: 时间范围（today/7d/30d/90d/all），默认 7d。
        db: 数据库会话。
        _user: 当前管理员用户。

    Returns:
        dict: 包含 total、today、security_events、api_calls、anomaly_rate、by_action 的统计响应。
    """
    since = _since(time_range)
    cond = (AuditLog.created_at >= since,) if since else ()

    total = (await db.execute(select(func.count(AuditLog.id)).where(*cond))).scalar() or 0
    sec = (await db.execute(
        select(func.count(AuditLog.id)).where(AuditLog.status != "success", *cond)
    )).scalar() or 0
    api = (await db.execute(
        select(func.count(AuditLog.id)).where(AuditLog.action == "api_call", *cond)
    )).scalar() or 0
    today = (await db.execute(select(func.count(AuditLog.id)).where(
        AuditLog.created_at >= start_of_today()
    ))).scalar() or 0

    rows = (await db.execute(
        select(AuditLog.action, func.count(AuditLog.id))
        .where(*cond).group_by(AuditLog.action).order_by(func.count(AuditLog.id).desc())
    )).all()
    return {"total": total, "today": today, "security_events": sec, "api_calls": api,
            "anomaly_rate": round(sec / max(total, 1) * 100, 1),
            "by_action": [{"action": a, "label": _ACTIONS.get(a, a), "count": c} for a, c in rows]}

# ── 导出 ──────────────────────────────────────────────

@router.get("/export", response_model=None)
async def export_audit_logs(
    format: Literal["json", "csv"] = Query("json"),
    time_range: str = Query("7d", alias="timeRange"),
    db: AsyncSession = Depends(get_db), _user: User = _ADMIN,
) -> dict[str, Any] | Response:
    """GET /api/v1/audit-logs/export — 导出审计日志（需 admin）。

    最多导出 1000 条，支持 JSON 和 CSV 格式。

    Args:
        format: 导出格式（"json" 或 "csv"），默认 json。
        time_range: 时间范围（today/7d/30d/90d/all），默认 7d。
        db: 数据库会话。
        _user: 当前管理员用户。

    Returns:
        dict | Response: JSON 格式返回包含 logs 列表的字典，CSV 格式返回文件下载响应。
    """
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(1000)
    if since := _since(time_range):
        stmt = stmt.where(AuditLog.created_at >= since)
    rows = (await db.execute(stmt)).scalars().all()

    if format == "csv":
        import csv
        import io
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["时间", "用户ID", "操作", "目标资源", "详情", "状态", "IP地址"])
        for r in rows:
            w.writerow([r.created_at.isoformat() if r.created_at else "",
                        str(r.user_id) if r.user_id else "系统",
                        _ACTIONS.get(r.action or "", r.action or ""),
                        r.resource or "", r.detail or "", r.status or "", r.ip_address or ""])
        return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": (
                            f"attachment; filename=audit-"
                            f"{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.csv"
                        )})

    return {"exported_at": datetime.now(timezone.utc).isoformat(), "count": len(rows),
            "logs": [{"time": r.created_at.isoformat() if r.created_at else "",
                      "user_id": str(r.user_id) if r.user_id else None,
                      "action": r.action, "resource": r.resource,
                      "detail": r.detail, "status": r.status, "ip_address": r.ip_address}
                     for r in rows]}

# ── 清除 ──────────────────────────────────────────────

@router.post("/purge")
async def purge_audit_logs(rule: PurgeRule, db: AsyncSession = Depends(get_db),
                           _user: User = Depends(get_admin_user)) -> dict[str, Any]:
    """POST /api/v1/audit-logs/purge — 按规则清除审计日志（需 admin）。

    支持按天数（older_than_days）、严重级别（severity）、操作类型（action）三种规则。
    dry_run=True 时仅统计匹配数，不执行删除。

    Args:
        rule: 清除规则（older_than_days / severity / action / dry_run）。
        db: 数据库会话。
        _user: 当前管理员用户（必须认证）。

    Returns:
        dict: 包含 rule、deleted_count/matched_count、dry_run、message 的响应。
    """
    if rule.older_than_days:
        cond = AuditLog.created_at < (
            utcnow() - timedelta(days=rule.older_than_days)
        )
        desc = f"清除 {rule.older_than_days} 天前的日志"
    elif rule.severity:
        cond = AuditLog.status == _STATUS_MAP.get(rule.severity, rule.severity)
        desc = f"清除严重级别为 {rule.severity} 的日志"
    elif rule.action:
        cond = AuditLog.action == rule.action
        desc = f"清除操作类型为 {_ACTIONS.get(rule.action, rule.action)} 的日志"
    else:
        raise HTTPException(status_code=400, detail="请指定 older_than_days、severity 或 action")

    count = (await db.execute(select(func.count(AuditLog.id)).where(cond))).scalar() or 0
    if rule.dry_run or count == 0:
        return {"rule": desc, ("matched_count" if rule.dry_run else "deleted_count"): count,
                "dry_run": rule.dry_run,
                "message": f"预检: 匹配 {count} 条" if rule.dry_run else "没有匹配记录"}

    await db.execute(delete(AuditLog).where(cond))
    await db.flush()
    return {"rule": desc, "deleted_count": count, "message": f"已删除 {count} 条"}

# ── 预检 ──────────────────────────────────────────────

@router.get("/purge/preview")
async def preview_purge(db: AsyncSession = Depends(get_db), _user: User = _ADMIN,
                         older_than_days: int | None = Query(None, ge=1, le=365)) -> dict[str, Any]:
    """GET /api/v1/audit-logs/purge/preview — 预检清除规则匹配数（需 admin）。

    Args:
        db: 数据库会话。
        _user: 当前管理员用户。
        older_than_days: 按天数预检匹配数（可选）。

    Returns:
        dict: 包含 total、by_age（按天数分组计数）、by_action_top5 的预检响应。
    """
    counts = {}
    if older_than_days:
        since = utcnow() - timedelta(days=older_than_days)
        counts[f"{older_than_days}天前"] = (await db.execute(
            select(func.count(AuditLog.id)).where(AuditLog.created_at < since)
        )).scalar() or 0

    for sev, db_s in _STATUS_MAP.items():
        counts[sev] = (await db.execute(
            select(func.count(AuditLog.id)).where(AuditLog.status == db_s)
        )).scalar() or 0

    top = (await db.execute(
        select(AuditLog.action, func.count(AuditLog.id))
        .group_by(AuditLog.action).order_by(func.count(AuditLog.id).desc()).limit(5)
    )).all()
    return {"total": (await db.execute(select(func.count(AuditLog.id)))).scalar() or 0,
            "by_age": counts,
            "by_action_top5": [
                {"action": a, "label": _ACTIONS.get(a, a), "count": c} for a, c in top
            ]}
