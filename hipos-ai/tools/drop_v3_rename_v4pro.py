"""阵容收口一次性数据清理（模型：deepseek-chat 下线 / deepseek-reasoner 收口 v4 档）。

背景：deepseek-chat（V3，无思考快档）全面下线；deepseek-reasoner（R1）收口为 v4 两档——
默认档收敛 deepseek-v4-flash、重型档 deepseek-v4-pro；代码/seed 已改，本脚本把存量 DB 里的
旧 id 引用收敛到位，幂等可重跑。

「系统默认档」与「重型模型引用」是两种语义，分开处理：
  · route_rules 三档 + system_config.default_model = 系统默认档载体（无显式模型的请求落这里）
    → 一律收敛 deepseek-v4-flash，与代码侧所有默认一致（v4-pro 仅作可选重型档）。
  · fallback_chain / flow_definition 等 = 具体模型引用 → 按语义 deepseek-chat→v4-flash、
    deepseek-reasoner→v4-pro。

执行动作（默认 --dry-run 只打印计划，加 --dry-run=no 才落库）：
  1. model_configs：删除 model_id='deepseek-chat' 行；model_id='deepseek-reasoner' 行——
     deepseek-v4-pro 行已存在（seed 补建）则删除旧行，否则改名 deepseek-v4-pro
     （价/上下文沿用原 R1 占位 $0.55/$2.19、65536，见 token_usage.BUILTIN_PRICING 注释）。
  2. agent_configs.model：内置 6 个 agent（rag_qa/code_review/data_analysis/translator/
     sql_agent/monitor）统一回 seed.py 默认 deepseek-v4-flash（含 DB 漂移的 data_analysis/
     monitor，原本陈旧地停在 deepseek-reasoner）；自定义 agent 引用旧 id 按
     deepseek-chat→v4-flash、deepseek-reasoner→v4-pro 语义替换。
  3. agent_configs.flow_definition JSON：内部旧模型 id 字串替换（当前 0 命中）。
  4. system_config.default_model → deepseek-v4-flash；gateway_config：
     route_rules 三档值收敛 deepseek-v4-flash；model_pricing 删除 deepseek-chat /
     deepseek-reasoner 键（deepseek-v4-flash/v4-pro 键已由 seed 补入同价，旧键冗余）；
     fallback_chain / experiment 按语义深度替换。
  5. work_flows.flow_definition JSON：按语义深度替换（存量流程节点曾以 deepseek-chat 为默认）。
  token_usage / 审计等历史统计行不改（保留历史 model 标签语义，成本已落 cost_estimate）。

用法（在 hipos-ai/ 下，.venv 激活）：
    python tools/drop_v3_rename_v4pro.py            # 只看计划
    python tools/drop_v3_rename_v4pro.py --dry-run=no
"""

import argparse
import asyncio
from typing import Any

from sqlalchemy import select

from src.infra.database import AsyncSessionLocal
from src.models.agent_config import AgentConfig
from src.models.model_config import GatewayConfig, ModelConfig
from src.models.system_config import SystemConfig
from src.models.workflow import Workflow

# seed.py builtin_agents 当前默认（V4 阵容全部落到 v4-flash）
_BUILTIN_DEFAULT = "deepseek-v4-flash"
# 「系统默认档」收敛目标：无显式模型的请求落 deepseek-v4-flash（与代码侧默认一致，
# 见 core/config.py LLM_DEFAULT_MODEL / model_config.route_rules JSON 默认值）
_SYSTEM_DEFAULT = "deepseek-v4-flash"

# 语义替换表（flow_definition / fallback_chain / experiment / 非内置 agent model 列的映射）：
# deepseek-reasoner 在「具体模型引用」语境下改名 deepseek-v4-pro；route_rules / default_model
# 这类「系统默认档」语境不走本表，单独收敛 _SYSTEM_DEFAULT（见 run()）。
_ID_MAP: dict[str, str] = {
    "deepseek-chat": "deepseek-v4-flash",
    "deepseek-reasoner": "deepseek-v4-pro",
}

_OLD_IDS = tuple(_ID_MAP)


def _emit(dry_run: bool, msg: str) -> None:
    """按 DRY/WRITE 前缀打印操作明细。"""
    print(f"[{'DRY' if dry_run else 'WRITE'}] {msg}")


def _swap_json(obj: Any) -> Any:
    """JSON 内所有字符串键/值的旧模型 id 深度替换（幂等）。"""
    if isinstance(obj, dict):
        return {_swap_json(k): _swap_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_swap_json(v) for v in obj]
    if isinstance(obj, str):
        for old, new in _ID_MAP.items():
            obj = obj.replace(old, new)
        return obj
    return obj


def _agent_target_model(row: AgentConfig) -> str | None:
    """agent 行旧 id → 新模型：内置回 seed 默认 v4-flash；自定义按语义映射。"""
    if row.model == "deepseek-chat":
        return "deepseek-v4-flash"
    if row.model == "deepseek-reasoner":
        return _BUILTIN_DEFAULT if row.is_builtin else "deepseek-v4-pro"
    return None


async def run(dry_run: bool) -> int:
    """执行收敛并打印计划/落库明细；返回计划改动条目数。"""
    planned = 0

    async with AsyncSessionLocal() as db:
        # 1. model_configs（model_id 唯一约束：改名撞已存在行会失败 → 先探测目标是否已建）
        rows = list((await db.execute(
            select(ModelConfig).where(ModelConfig.model_id.in_(_OLD_IDS))
        )).scalars().all())
        existing_ids = set(
            (await db.execute(select(ModelConfig.model_id))).scalars().all()
        )
        for r in rows:
            if r.model_id == "deepseek-chat":
                planned += 1
                _emit(dry_run, f"model_configs 删除行 model_id={r.model_id}")
                if not dry_run:
                    await db.delete(r)
            else:  # deepseek-reasoner
                if "deepseek-v4-pro" in existing_ids:
                    # seed 已建正牌 v4-pro 行（计价随 BUILTIN_PRICING 合并）→ 删旧行避免撞唯一键
                    planned += 1
                    _emit(dry_run, "model_configs 删除行 model_id=deepseek-reasoner"
                                    "（deepseek-v4-pro 已由 seed 建行）")
                    if not dry_run:
                        await db.delete(r)
                else:
                    if not dry_run:
                        r.model_id = "deepseek-v4-pro"
                        r.name = "DeepSeek V4 Pro"
                    planned += 1
                    _emit(dry_run, f"model_configs 改名 {r.model_id} → deepseek-v4-pro")

        # 2. agent_configs.model
        agents = list((await db.execute(
            select(AgentConfig).where(AgentConfig.model.in_(_OLD_IDS))
        )).scalars().all())
        for a in agents:
            target = _agent_target_model(a)
            if not target or target == a.model:
                continue
            planned += 1
            _emit(dry_run, f"agent_configs agent_id={a.agent_id} "
                           f"({'内置' if a.is_builtin else '自定义'}) model {a.model} → {target}")
            if not dry_run:
                a.model = target

        # 3+5. flow_definition JSON 深度替换（agent_configs + work_flows）
        for obj in agents:
            if isinstance(obj.flow_definition, dict):
                new = _swap_json(obj.flow_definition)
                if new != obj.flow_definition:
                    planned += 1
                    _emit(dry_run, f"agent_configs agent_id={obj.agent_id} flow JSON 替换")
                    if not dry_run:
                        obj.flow_definition = new
        for wf in (await db.execute(select(Workflow))).scalars().all():
            if isinstance(wf.flow_definition, dict):
                new = _swap_json(wf.flow_definition)
                if new != wf.flow_definition:
                    planned += 1
                    _emit(dry_run, f"work_flows id={wf.id} flow_definition JSON 替换")
                    if not dry_run:
                        wf.flow_definition = new

        # 4. system_config.default_model ——「系统默认档」载体 → 收敛 v4-flash
        sc = await db.get(SystemConfig, 1)
        if sc and sc.default_model in _OLD_IDS:
            planned += 1
            _emit(dry_run, f"system_config.default_model {sc.default_model} → {_SYSTEM_DEFAULT}")
            if not dry_run:
                sc.default_model = _SYSTEM_DEFAULT

        # 4. gateway_config JSON 列（三组语义分列处理）
        cfg = await db.get(GatewayConfig, 1)
        if cfg:
            # 4a. route_rules：system 默认档载体 → 各档值统一收敛 v4-flash
            rr = cfg.route_rules
            if isinstance(rr, dict) and any(v in _OLD_IDS for v in rr.values()):
                new_rr = {k: (_SYSTEM_DEFAULT if v in _OLD_IDS else v) for k, v in rr.items()}
                planned += 1
                _emit(dry_run, f"gateway_config.route_rules 收敛 → {_SYSTEM_DEFAULT}")
                if not dry_run:
                    cfg.route_rules = new_rr
            # 4b. model_pricing：删两个旧模型键（v4-flash/v4-pro 键已由 seed 补入，旧键冗余）
            mp = cfg.model_pricing
            if isinstance(mp, dict):
                stale = [k for k in mp if k in _OLD_IDS]
                if stale:
                    planned += 1
                    _emit(dry_run, f"gateway_config.model_pricing 删除旧键 {sorted(stale)}")
                    if not dry_run:
                        cfg.model_pricing = {k: v for k, v in mp.items() if k not in _OLD_IDS}
            # 4c. fallback_chain / experiment：具体模型引用 → 语义替换表
            for col in ("fallback_chain", "experiment"):
                raw = getattr(cfg, col)
                if not isinstance(raw, dict):
                    continue
                new = _swap_json(raw)
                if new != raw:
                    planned += 1
                    _emit(dry_run, f"gateway_config.{col} JSON 语义替换")
                    if not dry_run:
                        setattr(cfg, col, new)

        if not dry_run:
            await db.commit()
    print(f"\n计划改动条目数：{planned}（{'未落库' if dry_run else '已落库'}）")
    return planned


def main() -> None:
    """CLI 入口：--dry-run 默认只看计划；--dry-run=no 实际落库。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        default="yes",
        choices=["yes", "no"],
        help="yes=只打印计划（默认）；no=实际执行",
    )
    args = parser.parse_args()
    asyncio.run(run(args.dry_run != "no"))


if __name__ == "__main__":
    main()
