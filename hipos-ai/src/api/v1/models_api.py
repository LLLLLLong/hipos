"""模型网关 API —— 模型列表、统计、趋势、测试、自定义模型 CRUD、路由配置。

GET    /api/v1/models          → 模型列表（含实时指标；page/page_size 可选服务端分页）
GET    /api/v1/models/stats    → 用量统计
GET    /api/v1/models/trends   → 7日 Token 趋势
POST   /api/v1/models/test     → 模型测试（实时调用测延迟）
GET    /api/v1/models/config   → 读取路由配置
PUT    /api/v1/models/config   → 保存路由配置
POST   /api/v1/models          → 创建自定义模型
PUT    /api/v1/models/{id}     → 更新自定义模型
DELETE /api/v1/models/{id}     → 删除自定义模型
"""

import logging
import time
from datetime import timedelta
from math import ceil
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from openai import AsyncOpenAI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_optional_user, require_permission
from src.core.config import settings
from src.core.time_utils import start_of_today, utcnow
from src.crud.model_config_repository import ModelConfigRepository
from src.gateway.litellm_adapter import LiteLLMAdapter
from src.gateway.llm import AnthropicClient
from src.infra.database import get_db
from src.models.token_usage import TokenUsage
from src.models.user import User
from src.schemas.model_config import (
    CustomModelCreate,
    CustomModelOut,
    CustomModelUpdate,
    RouteConfigUpdate,
    TestModelRequest,
)

router = APIRouter(prefix="/models", tags=["models"])
_AUTH = Depends(get_optional_user)
logger = logging.getLogger(__name__)

def _mask(key: str) -> str:
    """对 API Key 脱敏：保留首尾若干字符，中间用 *** 替代。"""
    return "" if not key else key[:4] + "***" + key[-4:] if len(key) > 8 else key[:2] + "***"


def _to_api(m: Any) -> dict[str, Any]:
    """将 ModelConfig ORM 对象转换为 API 响应字典（含脱敏 API Key）。"""
    return {"id": m.model_id, "code": m.code or "", "name": m.name,
            "provider": m.provider, "pricing": m.pricing or "",
            "context_window": m.context_window or 0,
            "is_custom": not m.is_builtin, "is_active": m.is_active,
            "priority": m.priority or 1, "api_base_url": m.api_base_url or "",
            "api_key_masked": _mask(m.api_key or "")}


async def _enrich_metrics(models: list[dict[str, Any]], db: AsyncSession) -> None:
    """为模型列表补充今日调用次数、Token 消耗、费用、平均延迟。原地修改传入的 models 字典列表。"""
    ids = [m["id"] for m in models]
    if not ids:
        return
    # 一次聚合查询全部模型指标，避免对每个模型逐次查库（N+1）
    rows = (await db.execute(
        select(TokenUsage.model, func.count(TokenUsage.id),
               func.coalesce(func.sum(TokenUsage.total_tokens), 0),
               func.coalesce(func.sum(TokenUsage.cost_estimate), 0.0),
               func.coalesce(func.avg(TokenUsage.duration_ms), 0))
        .where(TokenUsage.model.in_(ids), TokenUsage.created_at >= start_of_today())
        .group_by(TokenUsage.model)
    )).all()
    metrics = {m: (calls, tokens, cost, avg) for m, calls, tokens, cost, avg in rows}
    for m in models:
        calls, tokens, cost, avg = metrics.get(m["id"], (0, 0, 0.0, 0))
        m.update(today_calls=calls or 0, today_tokens=int(tokens or 0),
                 today_cost=round(float(cost or 0), 4), avg_latency_ms=round(float(avg or 0)))
        m.setdefault("is_custom", False)


# ── 列表 + 统计 + 趋势 ─────────────────────────────────

@router.get("")
async def list_models(page: int | None = Query(None, ge=1),
                      page_size: int | None = Query(None, ge=1, le=100),
                      db: AsyncSession = Depends(get_db),
                      _user: User | None = _AUTH) -> dict[str, Any]:
    """[GET /api/v1/models] 模型列表（含实时指标；分页可选）。合并 DB 模型 + LiteLLM 可用模型。

    page/page_size 同传时按合并后数组切页并附 page/page_size/total_pages；不传
    page 维持全量返回（顶层恒为 models/total/default/litellm_available，无参消费方无感）。
    """
    repo = ModelConfigRepository(db)
    models = [_to_api(m) for m in await repo.list_all()]

    if LiteLLMAdapter.check_available():
        exist = {m["id"] for m in models}
        for lm in LiteLLMAdapter.list_models():
            if lm["id"] not in exist:
                models.append({"id": lm["id"], "name": lm.get("name", lm["id"]),
                               "code": "", "provider": lm.get("provider", "litellm"),
                               "pricing": "", "context_window": 0, "is_custom": False,
                               "is_active": True, "priority": 1, "api_base_url": "",
                               "api_key_masked": ""})

    total = len(models)
    items = (models[(page - 1) * page_size: page * page_size]
             if page is not None and page_size is not None else models)
    await _enrich_metrics(items, db)
    resp: dict[str, Any] = {"models": items, "total": total,
                            "default": settings.llm_default_model,
                            "litellm_available": LiteLLMAdapter.check_available()}
    if page is not None and page_size is not None:
        resp.update({"page": page, "page_size": page_size,
                     "total_pages": ceil(total / page_size)})
    return resp


@router.get("/stats")
async def model_stats(db: AsyncSession = Depends(get_db),
                      _user: User | None = _AUTH) -> dict[str, Any]:
    """[GET /api/v1/models/stats] 今日用量统计（总调用/Token/费用/延迟 + 按模型分组）。"""
    r = await db.execute(select(
        func.count(TokenUsage.id), func.coalesce(func.sum(TokenUsage.total_tokens), 0),
        func.coalesce(func.sum(TokenUsage.cost_estimate), 0.0),
        func.coalesce(func.avg(TokenUsage.duration_ms), 0),
    ).where(TokenUsage.created_at >= start_of_today()))
    calls, tokens, cost, avg = r.one()

    by_model = (await db.execute(
        select(TokenUsage.model, func.count(TokenUsage.id),
               func.sum(TokenUsage.total_tokens), func.sum(TokenUsage.cost_estimate))
        .where(TokenUsage.created_at >= start_of_today()).group_by(TokenUsage.model)
        .order_by(func.sum(TokenUsage.total_tokens).desc())
    )).all()
    return {"today": {"calls": calls or 0, "tokens": int(tokens or 0),
                      "cost": round(float(cost or 0), 4),
                      "avg_latency_ms": round(float(avg or 0))},
            "by_model": [
                {"model": m, "calls": c, "tokens": int(t or 0),
                 "cost": round(float(ct or 0), 4)}
                for m, c, t, ct in by_model
            ]}


@router.get("/trends")
async def model_trends(db: AsyncSession = Depends(get_db),
                       _user: User | None = _AUTH) -> dict[str, Any]:
    """[GET /api/v1/models/trends] 近 7 日每日 Token 消耗趋势 + 各模型分日用量。"""
    now = utcnow()
    days, names = [], set()
    for i in range(6, -1, -1):
        ds = (now - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
        de = ds + timedelta(days=1)
        total = int((await db.execute(select(func.coalesce(func.sum(TokenUsage.total_tokens), 0))
                      .where(TokenUsage.created_at >= ds,
                             TokenUsage.created_at < de))).scalar() or 0)
        rows = (await db.execute(
            select(TokenUsage.model, func.sum(TokenUsage.total_tokens))
            .where(TokenUsage.created_at >= ds,
                   TokenUsage.created_at < de).group_by(TokenUsage.model)
        )).all()
        models = {}
        for mn, tv in rows:
            if mn and tv:
                models[mn] = int(tv)
                names.add(mn)
        days.append({"date": ds.strftime("%m-%d"), "total": total, "models": models})
    return {"daily": days, "model_names": sorted(names)}


# ── 路由配置 ───────────────────────────────────────────

@router.get("/config")
async def get_route_config(db: AsyncSession = Depends(get_db),
                            _user: User | None = _AUTH) -> dict[str, Any]:
    """[GET /api/v1/models/config] 读取智能路由配置（策略/规则/价格/回退链）。"""
    cfg = await ModelConfigRepository(db).get_gateway_config()
    return {"smart_route": cfg.smart_route, "failover": cfg.failover,
            "route_rules": cfg.route_rules or {}, "fallback_chain": cfg.fallback_chain or {},
            "model_pricing": cfg.model_pricing or {},
            "latency_threshold_ms": cfg.latency_threshold_ms,
            "experiment": cfg.experiment or {}}


@router.put("/config")
async def update_route_config(
    data: RouteConfigUpdate, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("model", "write")),
) -> dict[str, Any]:
    """[PUT /api/v1/models/config] 保存智能路由配置，返回最新状态。"""
    repo = ModelConfigRepository(db)
    await repo.save_gateway_config(**data.model_dump(exclude_none=True))
    return await get_route_config(db)  # reuse read endpoint


# ── 模型测试 ───────────────────────────────────────────

@router.post("/test")
async def test_model(data: TestModelRequest, db: AsyncSession = Depends(get_db),
                     _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """[POST /api/v1/models/test] 模型连通性测试 —— 实时调用测延迟与响应（需登录）。"""
    model_id = data.model
    repo = ModelConfigRepository(db)
    cfg = await repo.get_by_model_id(model_id)

    if cfg and cfg.api_key and cfg.api_base_url:
        # 仅允许 https：自定义 base_url 走明文 http 会泄露 API Key
        if urlparse(cfg.api_base_url).scheme != "https":
            logger.warning("模型测试拒绝非 https base_url: %s", model_id)
            raise HTTPException(status_code=400, detail="自定义 base_url 仅支持 https://")
        api_key, base_url, provider = cfg.api_key, cfg.api_base_url, cfg.provider
    else:
        pmap = {"deepseek-v4-flash": "deepseek", "deepseek-v4-pro": "deepseek"}
        if settings.openai_api_key:
            pmap.update({"gpt-4o-mini": "openai", "gpt-4o": "openai"})
        if settings.anthropic_api_key:
            pmap["claude-sonnet-4-20250514"] = "anthropic"
        provider = pmap.get(model_id, "deepseek")
        ek = {"openai": (settings.openai_api_key, settings.openai_base_url),
              "deepseek": (settings.deepseek_api_key, settings.deepseek_base_url),
              "anthropic": (settings.anthropic_api_key, settings.anthropic_base_url)}
        api_key, base_url = ek.get(provider, ("", ""))
        if not api_key:
            api_key, base_url = settings.deepseek_api_key, settings.deepseek_base_url
            provider = "deepseek"

    if not api_key:
        return {"model": model_id, "error": "未配置 API Key", "latency_ms": 0, "output": ""}

    try:
        start = time.monotonic()
        if provider == "anthropic":
            result = await AnthropicClient(api_key).generate(
                model_id, messages=[{"role": "user", "content": data.prompt}],
                max_tokens=100, temperature=0)
            output = result.get("content", "")
            tokens = (result.get("usage") or {}).get("total_tokens", 0)
        else:
            resp = await AsyncOpenAI(api_key=api_key, base_url=base_url).chat.completions.create(
                model=model_id, messages=[{"role": "user", "content": data.prompt}],
                max_tokens=100, temperature=0)
            output = resp.choices[0].message.content or ""
            tokens = resp.usage.total_tokens if resp.usage else 0
        return {"model": model_id, "latency_ms": round((time.monotonic() - start) * 1000, 1),
                "output": output, "tokens": tokens}
    except Exception:
        logger.exception("模型测试失败: %s", model_id)
        return {"model": model_id, "error": "模型调用失败，请检查配置",
                "latency_ms": 0, "output": ""}


# ── 自定义模型 CRUD ────────────────────────────────────

def _check_editable(m: Any) -> None:
    """校验模型存在且非内置 —— 不存在抛 404，内置抛 400。"""
    if not m:
        raise HTTPException(status_code=404, detail="模型不存在")
    if m.is_builtin:
        raise HTTPException(status_code=400, detail="内置模型不可操作")


def _out(m: Any) -> CustomModelOut:
    """将 ModelConfig ORM 对象序列化为自定义模型 Pydantic 响应（含脱敏 Key）。"""
    return CustomModelOut(id=m.model_id, code=m.code or "", name=m.name,
                          provider=m.provider, api_base_url=m.api_base_url or "",
                          api_key_masked=_mask(m.api_key or ""),
                          priority=m.priority or 1, is_active=m.is_active,
                          context_window=m.context_window or 0, pricing=m.pricing or "")


@router.post("", status_code=201)
async def create_model(
    data: CustomModelCreate, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("model", "write")),
) -> CustomModelOut:
    """[POST /api/v1/models] 创建自定义模型，ID 重复返回 409。"""
    repo = ModelConfigRepository(db)
    if await repo.get_by_model_id(data.id):
        raise HTTPException(status_code=409, detail=f"模型 ID '{data.id}' 已存在")
    m = await repo.add({**data.model_dump(), "is_builtin": False})
    return _out(m)


@router.put("/{model_id}")
async def update_model(
    model_id: str, data: CustomModelUpdate, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("model", "write")),
) -> CustomModelOut:
    """[PUT /api/v1/models/{id}] 更新自定义模型配置。"""
    repo = ModelConfigRepository(db)
    _check_editable(await repo.get_by_model_id(model_id))
    return _out(await repo.update(model_id, data.model_dump(exclude_none=True)))


@router.delete("/{model_id}")
async def delete_model(
    model_id: str, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("model", "write")),
) -> dict[str, Any]:
    """[DELETE /api/v1/models/{id}] 删除自定义模型。内置模型不可删除。"""
    repo = ModelConfigRepository(db)
    _check_editable(await repo.get_by_model_id(model_id))
    await repo.delete(model_id)
    return {"detail": "ok"}
