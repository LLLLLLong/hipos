"""智能路由 —— 按档位策略选择模型。

规则（2026 起：无显式模型一律 R1，镜像 Claude Code 开箱即思考）：
  - 档位模型由管理员在 gateway_config.route_rules 显式指定（三档统一 R1，
    V3 仅显式指定时使用）；复杂度分层（simple/default/complex）保留层级
    语义供观测（reason 字段），不再决定模型差异。
  - pricing（model_pricing 按输出价归类）仅在某档位未显式指定时作候选来源。

增强能力：
  - 成本感知：档位未指定时，同档多候选模型选成本最低的
  - A/B 分流：按比例将请求路由到实验模型
  - 路由数据收集：完整决策日志供 AuditLog 写入

所有配置从 gateway_config 表读取，内存缓存 30 秒减少 DB 查询。
"""

import random
import re
import time
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.crud.model_config_repository import ModelConfigRepository

# ── 内存缓存 ──
_config_cache: dict[str, Any] | None = None
_config_cache_ts: float = 0.0
_CONFIG_CACHE_TTL: float = 30.0


async def _load_config(db: AsyncSession) -> dict[str, Any]:
    """从 gateway_config 表加载路由配置，带内存缓存。"""
    global _config_cache, _config_cache_ts
    now = time.time()
    if _config_cache is not None and (now - _config_cache_ts) < _CONFIG_CACHE_TTL:
        return _config_cache

    repo = ModelConfigRepository(db)
    cfg = await repo.get_gateway_config()

    _config_cache = {
        "smart_route": cfg.smart_route,
        "failover": cfg.failover,
        "route_rules": cfg.route_rules or {
            # DB 路由规则为空时的兜底：无显式模型一律 V4（思考默认开启）
            "simple": "deepseek-v4-flash",
            "default": "deepseek-v4-flash",
            "complex": "deepseek-v4-flash",
        },
        "fallback_chain": cfg.fallback_chain or {},
        "model_pricing": cfg.model_pricing or {},
        "experiment": cfg.experiment or {
            "enabled": False,
            "split_ratio": 0.3,
            "experiment_model": "",
            "control_model": "",
        },
    }
    _config_cache_ts = now
    return _config_cache


COMPLEX_PATTERNS = [
    r"(?i)(分析|计算|推理|求证|证明|优化|设计|架构|review|explain\s+why)",
    r"(?i)(code\s+review|debug|refactor)",
    r"(?i)(compare|comparison|trade.?off|pros?\s+and\s+cons?)",
]


def _get_tier_candidates(pricing: dict[str, Any]) -> dict[str, list[str]]:
    """根据模型定价将模型归类为 simple/default/complex 候选列表。"""
    if not pricing:
        return {"simple": [], "default": [], "complex": []}

    complex_models: list[str] = []
    simple_default: list[str] = []

    for model, price in pricing.items():
        output_price = price.get("output", 0)
        is_complex = (
            output_price >= 2.0
            or "reasoner" in model
            or ("gpt-4" in model and "mini" not in model)
            or "claude-sonnet" in model
            or "claude-opus" in model
        )
        if is_complex:
            complex_models.append(model)
        else:
            simple_default.append(model)

    return {
        "simple": list(simple_default),
        "default": list(simple_default) + list(complex_models),
        "complex": list(complex_models) if complex_models else list(simple_default),
    }


def _cost_sort_key(model: str, pricing: dict[str, Any]) -> float:
    """计算模型的成本排序键（input + output 单价之和）。

    Args:
        model: 模型名称。
        pricing: 模型定价字典，格式为 {model: {"input": float, "output": float}}。

    Returns:
        模型的单位成本（越低越优先）。
    """
    p: dict[str, Any] = pricing.get(model, {})
    return float(p.get("input", 0)) + float(p.get("output", 0))


async def _route_internal(
    messages: list[dict[str, str]],
    default_model: str | None = None,
    db: AsyncSession | None = None,
    force_tier: str | None = None,
) -> dict[str, Any]:
    """核心路由逻辑，返回完整决策信息 dict。

    Args:
        messages: 对话消息列表。
        default_model: 调用方显式指定模型（最高优先级，None 时走智能路由）。
        db: 数据库会话（None 时使用内置默认路由规则）。
        force_tier: 强制指定复杂度档位（simple/default/complex）——调用方基于任务画像
            跳过关键词/长度自动判定时使用；None 表示按输入特征自动分层。
    """
    cfg: dict[str, Any] = await _load_config(db) if db else {
        "smart_route": True, "failover": True,
        # 开箱即思考：无显式模型一律 V4（三档统一，V3 仅显式指定）。
        # 与 DB gateway_config.route_rules（model_config 默认同值）保持一致。
        "route_rules": {
            "simple": "deepseek-v4-flash",
            "default": "deepseek-v4-flash",
            "complex": "deepseek-v4-flash",
        },
        "fallback_chain": {}, "model_pricing": {},
        "experiment": {
            "enabled": False,
            "split_ratio": 0.3,
            "experiment_model": "",
            "control_model": "",
        },
    }
    rules = cfg.get("route_rules", {})
    pricing = cfg.get("model_pricing", {})
    experiment_cfg = cfg.get("experiment", {})
    tier_candidates = _get_tier_candidates(pricing)

    result: dict[str, Any] = {
        "model": rules.get("default", "deepseek-v4-flash"),
        "input_length": 0,
        "reason": "default",
        "matched_pattern": None,
        "experiment_group": None,
        "candidates": [],
    }

    # ── 智能路由开关关闭 → 直通默认模型，不做复杂度路由 ──
    if not cfg.get("smart_route", True):
        result["model"] = default_model or result["model"]
        result["reason"] = "smart_route_disabled"
        return result

    # ── 调用方指定模型 → 最高优先级（先校验模型已注册，未注册报 400）──
    if default_model:
        if db is not None and not await ModelConfigRepository(db).get_by_model_id(
            default_model
        ):
            raise HTTPException(
                status_code=400, detail=f"模型 '{default_model}' 不存在"
            )
        result["model"] = default_model
        result["reason"] = "user_specified"
        return result

    # ── 获取最后一条用户消息 ──
    user_msgs = [m["content"] for m in messages if m["role"] == "user"]
    if not user_msgs:
        return result

    last_input = user_msgs[-1]
    length = len(last_input)
    result["input_length"] = length

    # ── 确定复杂度层级 ──
    # 2026 政策：无显式模型一律 R1（开箱即思考），三档映射同值，复杂度分层仅保留
    # 层级语义（reason 字段）供观测；force_tier 仅跳过关键词/长度判定，模型输出不变。
    tier = force_tier or "default"
    if force_tier is None:
        if length > 500:
            tier = "complex"
        else:
            for pattern in COMPLEX_PATTERNS:
                if re.search(pattern, last_input):
                    tier = "complex"
                    result["matched_pattern"] = pattern
                    break

        if tier == "default" and length < 50 and not any(
            c in last_input for c in "代码编程debug分析优化"
        ):
            tier = "simple"

        result["reason"] = "complexity"
    else:
        result["reason"] = f"forced_{tier}"

    # ── 获取该层级的候选模型 ──
    # route_rules 是档位的权威答案（管理员在「路由规则」UI 直接配置三档模型，
    # 2026 政策三档统一 R1）；model_pricing 按价归类仅在档位未显式指定时兜底。
    # 不能用价格桶静默盖掉 route_rules：简单问答会被按价归回便宜模型（chat），
    # 使管理员配的 reasoner 档位失效。
    tier_model = rules.get(tier)
    if tier_model:
        candidates = [tier_model]
    else:
        candidates = tier_candidates.get(tier, [])
        if not candidates:
            candidates = [rules.get("default", "deepseek-v4-flash")]

    result["candidates"] = list(candidates)

    # ── 成本感知（档位未显式指定、该档存在多候选时）──
    if pricing and len(candidates) > 1:
        candidates = sorted(candidates, key=lambda m: _cost_sort_key(m, pricing))
        if result["reason"] == "complexity":
            result["reason"] = "cost"

    selected_model = candidates[0] if candidates else rules.get("default", "deepseek-v4-flash")

    # ── A/B 分流 ──
    if experiment_cfg.get("enabled"):
        control = experiment_cfg.get("control_model", "")
        experiment = experiment_cfg.get("experiment_model", "")
        if control and experiment:
            split = experiment_cfg.get("split_ratio", 0.3)
            if random.random() < split:
                selected_model = experiment
                result["experiment_group"] = "experiment"
                result["reason"] = "ab_test"
            else:
                # control group keeps the originally selected model
                result["experiment_group"] = "control"

    result["model"] = selected_model
    return result


async def route(messages: list[dict[str, str]], default_model: str | None = None,
                db: AsyncSession | None = None) -> str:
    """根据输入特征选择模型。"""
    info = await _route_internal(messages, default_model=default_model, db=db)
    return str(info["model"])


async def resolve_default_model(db: AsyncSession | None = None) -> str:
    """agent 等无显式模型路径的默认档：DB gateway_config.route_rules.default。

    只取默认档，不参与复杂度关键词升档（agent 默认档固定跟随 DB 路由
    默认，管理员改 DB 即生效）；无 DB / 未配置时回退 settings.llm_default_model。
    """
    if db is not None:
        try:
            cfg = await _load_config(db)
            rules = cfg.get("route_rules") or {}
            if rules.get("default"):
                return str(rules["default"])
        except Exception:
            pass
    return settings.llm_default_model
