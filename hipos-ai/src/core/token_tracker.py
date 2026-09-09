"""Token 消耗追踪器 —— 在 LLM 调用处埋点，异步写入 usage 记录 + 可靠性聚合。"""

import math
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.time_utils import utcnow
from src.core.usage_context import usage_principal_var
from src.crud.model_config_repository import ModelConfigRepository
from src.models.conversation import Message
from src.models.feedback import CATEGORIES, RATING_DISLIKE, RATING_LIKE, Feedback
from src.models.token_usage import TokenUsage

# 归属维度的 "不可追溯/无归属" 归桶键（message_id 空、消息被删或列空 → 前端呈现"未知"）
QUALITY_DIM_UNKNOWN = "_unknown"

# 错误分类稳定小集合（与 src/gateway/enhanced.py 保持一致，勿各自扩展）
FINISH_SUCCESS = "success"
FINISH_ERROR = "error"
ERROR_TYPES = ("timeout", "rate_limit", "network", "provider_error", "circuit_open", "other")


async def _resolve_cost(
    db: AsyncSession,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    cost: float | None,
) -> float:
    """成本解析——显式 cost 直通；0-token 行（失败/cache-hit/embedding 外）免 DB 读记 0。

    真实计费调用读 gateway_config.model_pricing 传入 estimate_cost（函数内 DB 优先、
    内置回落）；DB 读失败只告警回落内置价，绝不阻塞记账/响应。

    Returns:
        美元成本（round 6）。
    """
    if cost is not None:
        return cost
    if not (prompt_tokens or completion_tokens):
        return 0.0
    try:
        cfg = await ModelConfigRepository(db).get_gateway_config()
        pricing = cfg.model_pricing or {}
    except Exception:
        pricing = {}
    return TokenUsage.estimate_cost(model, prompt_tokens, completion_tokens, pricing=pricing)


async def log_usage(
    db: AsyncSession,
    user_id: uuid.UUID | None = None,
    model: str = "deepseek-v4-flash",
    endpoint: str = "/chat",
    conversation_id: uuid.UUID | None = None,
    workflow_execution_id: uuid.UUID | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    reasoning_tokens: int | None = None,
    cache_hit: int = 0,
    duration_ms: int = 0,
    finish_status: str = FINISH_SUCCESS,
    error_type: str | None = None,
    ip_address: str | None = None,
    cost: float | None = None,
) -> None:
    """记录一次 LLM 调用的 Token 消耗。

    历史语义：log_usage 只在调用成功后写入 → finish_status 默认 success；
    失败行由网关出口以 finish_status="error"+error_type 显式覆盖。
    conversation_id（可选）：会话级成本归属——会话预算按此累计。
    workflow_execution_id（可选）：工作流执行成本归属——带该 id 的 run
    （manual/webhook/定时/客服）内全部成功调用按单次执行聚合；无则 None 不归属。
    cost（可选）：显式成本覆盖——embedding 无 LLM 价口径，记账传 cost=0.0
    短路计价（与未知模型记 0 语义一致）；None 时按价源顺序解析：
    DB gateway_config.model_pricing 优先 → 内置 BUILTIN_PRICING 回落。
    """
    cost = await _resolve_cost(db, model, prompt_tokens, completion_tokens, cost)

    # 用量主体：认证层经 ContextVar 注入调用凭证；无主体（站内 JWT/后台）留空
    principal = usage_principal_var.get()
    record = TokenUsage(
        user_id=user_id,
        model=model,
        endpoint=endpoint,
        conversation_id=conversation_id,
        workflow_execution_id=workflow_execution_id,
        principal_kind=principal[0] if principal else None,
        principal_id=uuid.UUID(principal[1]) if principal else None,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens or (prompt_tokens + completion_tokens),
        reasoning_tokens=reasoning_tokens,
        cache_hit=cache_hit,
        duration_ms=duration_ms,
        finish_status=finish_status,
        error_type=error_type if finish_status == FINISH_ERROR else None,
        cost_estimate=cost,
        ip_address=ip_address,
    )
    db.add(record)
    await db.flush()


def estimate_tokens(
    messages: list[dict[str, Any]], content: str = ""
) -> dict[str, int]:
    """字符数→token 兜底估算（约 4 字符 ≈ 1 token），usage 缺失时供网关出口记账。

    Args:
        messages: OpenAI 格式消息列表（prompt 部分）。
        content: 模型输出文本（completion 部分）。

    Returns:
        {"prompt_tokens": N, "completion_tokens": N}。
    """
    prompt_chars = sum(
        len(str(m.get("content", ""))) for m in messages if isinstance(m, dict)
    )
    return {
        "prompt_tokens": max(1, prompt_chars // 4),
        "completion_tokens": max(0, len(content or "") // 4),
    }


def _percentile(durations: list[int], p: float) -> int | None:
    """最近秩法计算延迟分位（ms）；空序列返回 None。"""
    if not durations:
        return None
    s = sorted(durations)
    return s[min(len(s) - 1, max(0, math.ceil(p / 100 * len(s)) - 1))]


async def get_reliability_stats(
    db: AsyncSession,
    *,
    since: datetime,
    days: int = 7,
    model: str | None = None,
    endpoint: str | None = None,
    group_by: str | None = None,
) -> dict[str, Any]:
    """可靠性聚合 —— 调用级成功率 + 延迟分位 + 错误分布（全局，不按用户过滤）。

    历史行 finish_status 为空（旧版本仅成功调用才落库）→ 按 success 计；
    延迟分位仅统计成功行（失败行时长受即时 429/401 干扰，会拉低分位失真）。

    Args:
        db: 数据库会话。
        since: 起始时间（naive UTC）。
        days: 统计窗口天数（生成 by_day 日历，默认 7）。
        model: 可选，按模型过滤。
        endpoint: 可选，按端点过滤。
        group_by: 可选 "model" | "endpoint"，额外返回逐组成功率与延迟分位。

    Returns:
        dict: {"total_calls", "success_calls", "error_calls", "success_rate",
               "latency_ms": {p50/p95/p99}, "error_top": [{error_type, count}],
               "by_day": [{date, calls, p95_ms}], "groups": [...]}。
    """
    ok_cond = (TokenUsage.finish_status.is_(None)) | (TokenUsage.finish_status == FINISH_SUCCESS)
    err_sum = func.coalesce(
        func.sum(case((TokenUsage.finish_status == FINISH_ERROR, 1), else_=0)), 0
    )
    flt: list[Any] = [TokenUsage.created_at >= since]
    if model:
        flt.append(TokenUsage.model == model)
    if endpoint:
        flt.append(TokenUsage.endpoint == endpoint)
    key_col = (TokenUsage.model if group_by == "model"
               else TokenUsage.endpoint if group_by == "endpoint" else None)

    # 每组/全窗口：调用总数 + 错误数（一次聚合）
    agg = select(func.count(TokenUsage.id), err_sum.label("err")).where(*flt)
    if key_col is not None:
        agg = agg.add_columns(key_col).group_by(key_col)
    agg_rows = (await db.execute(agg)).all()

    # 成功行时长（含日期与组键），Python 侧算分位——窗口有界，直查即可
    dur_cols: list[Any] = [TokenUsage.duration_ms, func.date(TokenUsage.created_at).label("day")]
    if key_col is not None:
        dur_cols.append(key_col)
    dur_rows = (await db.execute(select(*dur_cols).where(*flt, ok_cond))).all()

    # 全窗口分桶
    if key_col is None:
        total = int(agg_rows[0][0]) if agg_rows else 0
        err = int(agg_rows[0][1]) if agg_rows else 0
        ok = total - err
    else:
        total = sum(int(r[0]) for r in agg_rows)
        err = sum(int(r[1]) for r in agg_rows)
        ok = total - err

    # 全窗口/逐日成功行时长
    by_day_durs: dict[str, list[int]] = {}
    for row in dur_rows:
        dur, day = row[0], str(row[1])
        by_day_durs.setdefault(day, []).append(int(dur or 0))

    all_durations = [int(d or 0) for d, _day, *_ in dur_rows]
    latency = {"p50": _percentile(all_durations, 50),
               "p95": _percentile(all_durations, 95),
               "p99": _percentile(all_durations, 99)}

    # 错误 top5
    err_top_stmt = (
        select(TokenUsage.error_type, func.count(TokenUsage.id))
        .where(*flt, TokenUsage.finish_status == FINISH_ERROR,
               TokenUsage.error_type.is_not(None))
        .group_by(TokenUsage.error_type)
        .order_by(func.count(TokenUsage.id).desc())
        .limit(5)
    )
    error_top = [{"error_type": et, "count": c}
                 for et, c in (await db.execute(err_top_stmt)).all()]

    # by_day 日历（0/None 填充缺日，供前端趋势图）
    by_day: list[dict[str, Any]] = []
    for i in range(days - 1, -1, -1):
        ds = (since.replace(hour=0, minute=0, second=0, microsecond=0)
              + timedelta(days=i)).strftime("%Y-%m-%d")
        durs = by_day_durs.get(ds, [])
        by_day.append({"date": ds, "calls": len(durs), "p95_ms": _percentile(durs, 95)})

    result: dict[str, Any] = {
        "total_calls": total,
        "success_calls": ok,
        "error_calls": err,
        "success_rate": round(ok / total, 4) if total else None,
        "latency_ms": latency,
        "error_top": error_top,
        "by_day": by_day,
    }
    if key_col is not None:
        # 逐组：聚合行顺序 = (count, err_sum, key)；成功行时长按组收集
        group_durs: dict[str, list[int]] = {}
        for row in dur_rows:
            dur, _day, gk = row[0], row[1], row[2]
            group_durs.setdefault(gk, []).append(int(dur or 0))
        groups = []
        for cnt, e, gk in agg_rows:
            gd = group_durs.get(gk, [])
            g_ok = int(cnt) - int(e)
            groups.append({
                "key": gk, "calls": int(cnt), "success_calls": g_ok,
                "error_calls": int(e),
                "success_rate": round(g_ok / int(cnt), 4) if cnt else None,
                "latency_ms": {"p50": _percentile(gd, 50),
                               "p95": _percentile(gd, 95),
                               "p99": _percentile(gd, 99)},
            })
        result["groups"] = sorted(groups, key=lambda g: -g["calls"])
    return result


async def get_quality_stats(
    db: AsyncSession,
    *,
    since: datetime,
    days: int = 7,
    rating: str | None = None,
    category: str | None = None,
    group_by: str | None = None,
) -> dict[str, Any]:
    """质量聚合 —— feedback 回收满意度/分类分布/resolved 率/逐日趋势（全局，不按用户过滤）。

    所有 facet（总览/分类/逐日）在同窗口同过滤下一次聚合，不逐表反复扫；
    category=null 归"未分类"（返回键 None）；分类枚举取自 src/models/feedback.py CATEGORIES，
    未知脏值兜底追加到末尾，聚合对脏数据不崩溃。
    group_by="model"|"agent" 时经 message_id 关联 messages 取生成消息的归属列分组：
    message_id 空/消息被删(message_id SET NULL)/归属列空 一并归 QUALITY_DIM_UNKNOWN，
    一次 group-by 聚合返回全部组，不逐组扫表。

    Args:
        db: 数据库会话。
        since: 起始时间（naive UTC）。
        days: 统计窗口天数（生成 by_day 日历，默认 7）。
        rating: 可选，按 like/dislike 过滤。
        category: 可选，按分类过滤。
        group_by: 可选 "model" | "agent"，额外返回按维度归组的质量指标。

    Returns:
        dict: {"total", "likes", "dislikes", "satisfaction_rate",
               "resolved_count", "resolved_rate",
               "by_category": [{category, count}],
               "by_day": [{date, feedback_count, like_count, dislike_count}]}；
               group_by 设定时追加 {"dimension": "model"|"agent",
               "groups": [{key, feedback_count, likes, dislikes, satisfaction_rate,
                           resolved_count, resolved_rate}]}（按 feedback_count 降序）。
    """
    like_cond = Feedback.rating == RATING_LIKE
    dislike_cond = Feedback.rating == RATING_DISLIKE
    flt: list[Any] = [Feedback.created_at >= since]
    if rating:
        flt.append(Feedback.rating == rating)
    if category:
        flt.append(Feedback.category == category)

    # 总览：总数 + 好评/差评/已处理一次聚合
    total, likes, dislikes, resolved = (await db.execute(
        select(
            func.count(Feedback.id),
            func.coalesce(func.sum(case((like_cond, 1), else_=0)), 0),
            func.coalesce(func.sum(case((dislike_cond, 1), else_=0)), 0),
            func.coalesce(func.sum(case((Feedback.resolved.is_(True), 1), else_=0)), 0),
        ).where(*flt)
    )).one()

    # 分类分布：稳定序 = 已知 4 类 + 未分类(null) + 未知脏值兜底（含 0 补位）
    cat_rows = (await db.execute(
        select(Feedback.category, func.count(Feedback.id))
        .where(*flt).group_by(Feedback.category)
    )).all()
    cat_map: dict[str | None, int] = {}
    for c, n in cat_rows:
        cat_map[c] = n
    extra = sorted(c for c in cat_map if c not in CATEGORIES and c is not None)
    by_category = [
        {"category": c, "count": cat_map.get(c, 0)}
        for c in (*CATEGORIES, None, *extra)
    ]

    # 逐日：反馈数 + 好评/差评
    day_rows = (await db.execute(
        select(
            func.date(Feedback.created_at).label("day"),
            func.count(Feedback.id),
            func.coalesce(func.sum(case((like_cond, 1), else_=0)), 0),
            func.coalesce(func.sum(case((dislike_cond, 1), else_=0)), 0),
        ).where(*flt).group_by(func.date(Feedback.created_at))
    )).all()
    day_map = {str(d): (c, lk, dk) for d, c, lk, dk in day_rows}
    by_day: list[dict[str, Any]] = []
    for i in range(days - 1, -1, -1):
        ds = (since.replace(hour=0, minute=0, second=0, microsecond=0)
              + timedelta(days=i)).strftime("%Y-%m-%d")
        c, lk, dk = day_map.get(ds, (0, 0, 0))
        by_day.append({"date": ds, "feedback_count": c, "like_count": lk, "dislike_count": dk})

    rated = likes + dislikes
    result: dict[str, Any] = {
        "total": int(total),
        "likes": int(likes),
        "dislikes": int(dislikes),
        "satisfaction_rate": round(int(likes) / int(rated), 4) if rated else None,
        "resolved_count": int(resolved),
        "resolved_rate": round(int(resolved) / int(total), 4) if total else None,
        "by_category": by_category,
        "by_day": by_day,
    }
    if group_by in ("model", "agent"):
        # 维度分组：feedback LEFT JOIN messages（message_id 空/消息删/列空 → NULL → _unknown），
        # 单次 group-by 聚合取全部组，组内复用总览语义（like_cond/dislike_cond/resolved）
        dim_col: Any = Message.model if group_by == "model" else Message.agent
        gk_col = func.coalesce(dim_col, QUALITY_DIM_UNKNOWN).label("gk")
        group_rows = (await db.execute(
            select(
                gk_col,
                func.count(Feedback.id),
                func.coalesce(func.sum(case((like_cond, 1), else_=0)), 0),
                func.coalesce(func.sum(case((dislike_cond, 1), else_=0)), 0),
                func.coalesce(func.sum(case((Feedback.resolved.is_(True), 1), else_=0)), 0),
            )
            .select_from(Feedback)
            .outerjoin(Message, Feedback.message_id == Message.id)
            .where(*flt)
            .group_by(gk_col)
        )).all()
        groups = []
        for gk, cnt, lk, dk, rs in group_rows:
            g_rated = int(lk) + int(dk)
            groups.append({
                "key": gk,
                "feedback_count": int(cnt),
                "likes": int(lk),
                "dislikes": int(dk),
                "satisfaction_rate": round(int(lk) / g_rated, 4) if g_rated else None,
                "resolved_count": int(rs),
                "resolved_rate": round(int(rs) / int(cnt), 4) if int(cnt) else None,
            })
        result["dimension"] = group_by
        result["groups"] = sorted(groups, key=lambda g: -g["feedback_count"])
    return result


async def get_dashboard_stats(
    db: AsyncSession, user_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """获取 Token 消耗仪表盘统计 —— 总数 + 按模型 + 按日。

    Returns:
        {"total": {"tokens": N, "calls": N, "cost": N}, "by_model": [...], "by_day": [...]}
    """
    total_stmt = select(
        func.coalesce(func.sum(TokenUsage.total_tokens), 0),
        func.count(TokenUsage.id),
        func.coalesce(func.sum(TokenUsage.cost_estimate), 0.0),
    )
    if user_id:
        total_stmt = total_stmt.where(TokenUsage.user_id == user_id)

    result = await db.execute(total_stmt)
    total_tokens, total_calls, total_cost = result.one()

    # 按模型
    model_stmt = select(
        TokenUsage.model,
        func.sum(TokenUsage.total_tokens),
        func.count(TokenUsage.id),
        func.sum(TokenUsage.cost_estimate),
    ).group_by(TokenUsage.model).order_by(func.sum(TokenUsage.total_tokens).desc())

    if user_id:
        model_stmt = model_stmt.where(TokenUsage.user_id == user_id)

    model_result = await db.execute(model_stmt)
    by_model = [
        {"model": m, "tokens": t or 0, "calls": c, "cost": round(cost or 0, 4)}
        for m, t, c, cost in model_result.all()
    ]

    return {
        "total": {
            "tokens": int(total_tokens),
            "calls": total_calls,
            "cost": round(float(total_cost), 4),
        },
        "by_model": by_model,
    }


async def get_session_budget_stats(
    db: AsyncSession,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
) -> dict[str, float | int]:
    """会话级成本累计 —— 单个会话累计成本 + 调用数（供会话预算判定）。

    只累计成功行（finish_status 为 NULL 的历史成功行或 "success"）：失败行显式 WHERE
    排除（现失败行 cost 为 0，显式化防御未来失败行携带成本流入会话预算）。会话归属列
    conversation_id 自引入起写入，更早历史行该列为 NULL 不参与（旧会话从启用起累计）。
    user_id 传入时追加用户维度过滤——防冒用他人 conversation_id 污染其会话预算。

    Args:
        db: 数据库会话。
        conversation_id: 会话 UUID。
        user_id: 归属用户 UUID（可选；None 不按用户过滤，工具/后台聚合用）。

    Returns:
        {"calls": N, "cost": 累计成本}。
    """
    flt = [
        TokenUsage.conversation_id == conversation_id,
        (TokenUsage.finish_status.is_(None))
        | (TokenUsage.finish_status == FINISH_SUCCESS),
    ]
    if user_id is not None:
        flt.append(TokenUsage.user_id == user_id)
    row = (
        await db.execute(
            select(
                func.count(TokenUsage.id),
                func.coalesce(func.sum(TokenUsage.cost_estimate), 0.0),
            ).where(*flt)
        )
    ).one()
    calls, cost = int(row[0]), float(row[1])
    return {"calls": calls, "cost": round(cost, 6)}


async def get_workflow_execution_usage(
    db: AsyncSession,
    workflow_execution_id: uuid.UUID,
) -> dict[str, float | int]:
    """单次工作流执行的 usage 聚合 —— 按 workflow_execution_id 累计成功 LLM 调用。

    口径与会话预算一致：只累计成功行（finish_status 为 NULL 的历史成功行或 "success"），
    失败行显式排除——现失败行 token/cost 为 0，显式化防御未来失败行携带成本流入执行成本。
    执行完成落库时调用，聚合结果回写 workflow_executions 的 cost/total_tokens 列。

    Args:
        db: 数据库会话。
        workflow_execution_id: 工作流执行 UUID。

    Returns:
        {"calls": N, "total_tokens": N, "cost": 累计成本}。
    """
    flt = [
        TokenUsage.workflow_execution_id == workflow_execution_id,
        (TokenUsage.finish_status.is_(None))
        | (TokenUsage.finish_status == FINISH_SUCCESS),
    ]
    row = (
        await db.execute(
            select(
                func.count(TokenUsage.id),
                func.coalesce(func.sum(TokenUsage.total_tokens), 0),
                func.coalesce(func.sum(TokenUsage.cost_estimate), 0.0),
            ).where(*flt)
        )
    ).one()
    calls, tokens, cost = int(row[0]), int(row[1]), float(row[2])
    return {"calls": calls, "total_tokens": tokens, "cost": round(cost, 6)}


async def get_principal_usage_stats(
    db: AsyncSession,
    principal_ids: list[uuid.UUID],
    days: int = 30,
) -> dict[str, Any]:
    """嵌入方用量聚合 —— 按调用凭证主体（api_key/SA）累计用量。

    一次 group-by 聚合；calls 含失败行、error_calls 单列（口径同 get_dashboard_stats），
    tokens/cost 仅成功行自然累积（失败行计 0）。窗口按 utcnow-days 过滤（与站内统计同源）。

    Args:
        db: 数据库异步会话。
        principal_ids: 归属凭证 UUID 集合（该 owner 名下 api_key/SA id），空则返回空。
        days: 统计窗口天数（默认 30）。

    Returns:
        {"items": [{principal_kind, principal_id, calls, error_calls, tokens,
                    cost, last_used_at}], "days": N}，按 calls 降序。
    """
    if not principal_ids:
        return {"items": [], "days": days}
    since = utcnow() - timedelta(days=days)
    rows = (
        await db.execute(
            select(
                TokenUsage.principal_kind,
                TokenUsage.principal_id,
                func.count(TokenUsage.id),
                func.coalesce(func.sum(TokenUsage.total_tokens), 0),
                func.coalesce(func.sum(TokenUsage.cost_estimate), 0.0),
                func.coalesce(
                    func.sum(case((TokenUsage.finish_status == FINISH_ERROR, 1), else_=0)), 0
                ),
                func.max(TokenUsage.created_at),
            )
            .where(
                TokenUsage.principal_id.in_(principal_ids),
                TokenUsage.created_at >= since,
            )
            .group_by(TokenUsage.principal_kind, TokenUsage.principal_id)
        )
    ).all()
    items = [
        {
            "principal_kind": kind,
            "principal_id": str(pid),
            "calls": int(calls),
            "error_calls": int(errors),
            "tokens": int(tokens),
            "cost": round(float(cost), 4),
            "last_used_at": last_used,
        }
        for kind, pid, calls, tokens, cost, errors, last_used in rows
    ]
    return {"items": sorted(items, key=lambda i: -i["calls"]), "days": days}
