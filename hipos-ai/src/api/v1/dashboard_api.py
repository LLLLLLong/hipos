"""仪表盘 API —— 真实数据统计 + 可靠性聚合。

GET /api/v1/dashboard/analysis     → 聚合仪表盘数据
GET /api/v1/dashboard/stats        → 用量统计
GET /api/v1/dashboard/reliability  → 调用级可靠性（成功率/延迟分位/错误分布）
GET /api/v1/dashboard/quality      → 反馈质量聚合（满意度/分类分布/resolved 率/逐日趋势）
"""

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.core.time_utils import utcnow
from src.core.token_tracker import get_dashboard_stats, get_quality_stats, get_reliability_stats
from src.crud.skill_execution_repository import count_skill_executions
from src.infra.database import get_db
from src.models.conversation import Conversation
from src.models.feedback import CATEGORIES, RATINGS
from src.models.token_usage import TokenUsage
from src.models.user import User

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

# 可选筛选枚举从模型常量派生，避免硬编码（taxonomy 变更只改 models/feedback.py 一处）
_RATING_PATTERN = "^(" + "|".join(RATINGS) + ")$"
_CATEGORY_PATTERN = "^(" + "|".join(CATEGORIES) + ")$"

# ── stats ──────────────────────────────────────────────

@router.get("/stats")
async def dashboard_stats(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """GET /api/v1/dashboard/stats → 用量统计（Token 总量、调用次数、费用、会话数、按模型分布）。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户（需登录），仅统计该用户数据。

    Returns:
        dict: {"tokens", "calls", "cost", "total_conversations", "by_model"}。
    """
    uid = user.id
    ts = await get_dashboard_stats(db, uid)
    conv_count = (await db.execute(
        select(func.count(Conversation.id)).where(Conversation.user_id == uid) if uid
        else select(func.count(Conversation.id))
    )).scalar() or 0
    return {"tokens": ts["total"]["tokens"], "calls": ts["total"]["calls"],
            "cost": ts["total"]["cost"], "total_conversations": conv_count,
            "by_model": ts["by_model"]}

# ── analysis ───────────────────────────────────────────

async def _daily(
    db: AsyncSession, model: Any, date_col: Any, since: datetime,
    uid: Any = None, user_col: Any = None,
) -> dict[str, int]:
    """按天聚合某张表的记录数，返回 date->count 字典。

    Args:
        db: 数据库异步会话。
        model: SQLAlchemy ORM 模型类。
        date_col: 用于分组的日期列。
        since: 起始日期。
        uid: 可选，限定用户 ID。
        user_col: 可选，用户列（与 uid 配合使用）。

    Returns:
        dict: {日期字符串: 记录数}。
    """
    q = select(func.date(date_col).label("day"), func.count().label("count"))
    q = q.where(date_col >= since)
    if uid and user_col:
        q = q.where(user_col == uid)
    rows = (await db.execute(q.group_by(func.date(date_col)).order_by("day"))).all()
    # 键统一为 'YYYY-MM-DD' 字符串：PG date() 返回 datetime.date，转 str 后与调用方
    # strftime 字符串键对齐（不转 str 会全部 miss，趋势图全 0）
    return {str(r[0]): r[1] for r in rows}


@router.get("/analysis")
async def dashboard_analysis(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> dict[str, Any]:
    """GET /api/v1/dashboard/analysis → 聚合仪表盘数据。

    返回近 7 日调用趋势、会话趋势、模型分布、热门端点、总览指标。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户（需登录），仅统计该用户数据。

    Returns:
        dict: {"visit_data", "conversation_data", "model_distribution",
               "top_endpoints", "overview"}。
    """
    uid = user.id
    since = utcnow() - timedelta(days=6)

    daily_calls = await _daily(
        db, TokenUsage, TokenUsage.created_at, since, uid, TokenUsage.user_id
    )
    daily_convs = await _daily(
        db, Conversation, Conversation.created_at, since, uid, Conversation.user_id
    )

    # 模型分布
    q = select(TokenUsage.model, func.coalesce(func.sum(TokenUsage.total_tokens), 0)
               ).group_by(TokenUsage.model).order_by(func.sum(TokenUsage.total_tokens).desc())
    if uid:
        q = q.where(TokenUsage.user_id == uid)
    model_dist = [{"name": m, "tokens": int(t)} for m, t in (await db.execute(q)).all() if t]

    # 总览
    base = select(func.coalesce(func.sum(TokenUsage.total_tokens), 0), func.count(TokenUsage.id))
    if uid:
        base = base.where(TokenUsage.user_id == uid)
    tokens, calls = (await db.execute(base)).one()

    convs = (await db.execute(
        select(func.count(Conversation.id)).where(Conversation.user_id == uid) if uid
        else select(func.count(Conversation.id))
    )).scalar() or 0

    # 工作流执行次数 + 连接器调用次数（新增能力纳入统计）
    from src.models.connector import ConnectorCall
    from src.models.workflow_execution import WorkflowExecution
    wr_stmt = select(func.count(WorkflowExecution.id))
    if uid:
        wr_stmt = wr_stmt.where(WorkflowExecution.user_id == uid)
    workflow_runs = (await db.execute(wr_stmt)).scalar() or 0
    # ConnectorCall 无 user_id 列（仅关联 execution_id），无法按用户隔离，保留全站计数
    connector_calls = (await db.execute(select(func.count(ConnectorCall.id)))).scalar() or 0
    # 技能执行累计按当前用户（chat/workflow 激活归属到执行用户）
    skill_executions = await count_skill_executions(db, user_id=uid)

    # 热门端点
    top_stmt = select(TokenUsage.endpoint, func.count(TokenUsage.id))
    if uid:
        top_stmt = top_stmt.where(TokenUsage.user_id == uid)
    top_endpoints = (await db.execute(
        top_stmt.group_by(TokenUsage.endpoint)
        .order_by(func.count(TokenUsage.id).desc()).limit(5)
    )).all()

    return {
        "visit_data": [{"x": (since + timedelta(days=i)).strftime("%Y-%m-%d"),
                        "y": daily_calls.get((since + timedelta(days=i)).strftime("%Y-%m-%d"), 0)}
                       for i in range(7)],
        "conversation_data": [
            {
                "x": (since + timedelta(days=i)).strftime("%Y-%m-%d"),
                "y": daily_convs.get((since + timedelta(days=i)).strftime("%Y-%m-%d"), 0),
            }
            for i in range(7)
        ],
        "model_distribution": model_dist,
        "top_endpoints": [{"name": e, "count": c} for e, c in top_endpoints],
        "overview": {"total_tokens": int(tokens), "total_calls": calls,
                     "total_conversations": convs,
                     "total_skill_executions": skill_executions,
                     "workflow_executions": int(workflow_runs),
                     "connector_calls": int(connector_calls)},
    }


# ── reliability ────────────────────────────────────────

@router.get("/reliability")
async def dashboard_reliability(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
    model: str | None = Query(None, description="按模型过滤"),
    endpoint: str | None = Query(None, description="按端点过滤"),
    days: int = Query(7, ge=1, le=90, description="统计窗口天数（默认近 7 日，上限 90）"),
    group_by: str | None = Query(
        None, pattern="^(model|endpoint)$", description="按 model/endpoint 分组"
    ),
) -> dict[str, Any]:
    """GET /api/v1/dashboard/reliability → 调用级可靠性聚合（需登录）。

    全局口径（网关调用是基础设施健康，不按用户裁剪，与 models 页全局统计一致）。
    总调用数/成功率 + 成功行 p50/p95/p99 延迟 + 错误 top5（error_type）+ 逐日 p95 趋势。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（读端点，全局聚合不按用户过滤）。
        model: 可选模型过滤。
        endpoint: 可选端点过滤。
        days: 统计窗口天数（有界，默认 7，上限 90）。
        group_by: 可选 model/endpoint，返回逐组成功率与延迟分位。

    Returns:
        dict: {"total_calls", "success_calls", "error_calls", "success_rate",
               "latency_ms": {p50/p95/p99}, "error_top", "by_day", "groups"?}。
    """
    since = utcnow() - timedelta(days=days - 1)
    return await get_reliability_stats(
        db, since=since, days=days, model=model, endpoint=endpoint, group_by=group_by
    )


# ── quality（feedback 质量聚合）─────────────────────────

@router.get("/quality")
async def dashboard_quality(
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(get_current_user),
    days: int = Query(7, ge=1, le=90, description="统计窗口天数（默认近 7 日，上限 90）"),
    rating: str | None = Query(None, pattern=_RATING_PATTERN, description="按 like/dislike 过滤"),
    category: str | None = Query(None, pattern=_CATEGORY_PATTERN, description="按分类过滤"),
    group_by: str | None = Query(
        None, pattern="^(model|agent)$", description="按质量归属维度 model/agent 分组"
    ),
) -> dict[str, Any]:
    """GET /api/v1/dashboard/quality → 反馈质量聚合（需登录）。

    全局口径（与 reliability 一致，dashboard 运营视图不按用户裁剪）。
    总反馈数 + 满意率（like/(like+dislike)）+ 分类分布（null 归"未分类"，前端呈现）
    + resolved 率 + 逐日 like/dislike 趋势。comment 属 PII 不在此出口返回原文。
    group_by 时按归属列（生成模型名 / 产出通道）分组下钻，无归属归 "_unknown"。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（读端点，全局聚合不按用户过滤）。
        days: 统计窗口天数（有界，默认 7，上限 90）。
        rating: 可选 like/dislike 过滤。
        category: 可选分类过滤（枚举来自模型常量）。
        group_by: 可选 model/agent，返回逐组质量指标（同 reliability 分组风格）。

    Returns:
        dict: {"total", "likes", "dislikes", "satisfaction_rate",
               "resolved_count", "resolved_rate", "by_category", "by_day"}；
               group_by 设定时追加 "dimension" 与 "groups"。
    """
    since = utcnow() - timedelta(days=days - 1)
    return await get_quality_stats(
        db, since=since, days=days, rating=rating, category=category, group_by=group_by
    )
