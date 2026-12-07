"""流程触发服务 —— 状态变更触发 + 定时触发 + Webhook 触发（纯通用，不含业务语义）。"""

import asyncio
import logging
import re
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.crud.workflow_execution_repository import WorkflowExecutionRepository
from src.crud.workflow_repository import WorkflowRepository
from src.crud.workflow_trigger_repository import WorkflowTriggerRepository
from src.infra.database import AsyncSessionLocal
from src.models.workflow import Workflow
from src.services.workflow_runtime_service import run_and_record

logger = logging.getLogger(__name__)

_PARAM_RE = re.compile(r"\{\{([^{}]+)\}\}")

# 定时触发：每 60 秒扫描一次；同分钟去重走 executions 表（多 worker 下内存 dict 失效）
_SCHEDULE_POLL_SECONDS = 60

_croniter: Any
try:
    from croniter import croniter as _croniter  # 可选依赖：未安装时退化为内置 cron 匹配
except ImportError:
    _croniter = None


def _render_mapping(mapping: dict[str, Any] | None, params: dict[str, Any]) -> dict[str, Any]:
    """把 param_mapping 中的 {{key}} 替换为 params[key] 的值（缺失保留原样）。"""

    def _replace(m: re.Match[str]) -> str:
        key = m.group(1).strip()
        return str(params.get(key, m.group(0)))

    rendered: dict[str, Any] = {}
    for key, value in (mapping or {}).items():
        rendered[key] = _PARAM_RE.sub(_replace, value) if isinstance(value, str) else value
    return rendered


async def trigger_dispatch(source_type: str, status: str, params: dict[str, Any]) -> int:
    """通用状态变更触发：查规则 → 渲染参数 → 执行目标流程。返回触发的流程数。

    使用独立会话，任何失败只记日志不抛出，保证不阻断调用方（如工单开单/改状态）。
    """
    triggered = 0
    try:
        async with AsyncSessionLocal() as db:
            rules = await WorkflowTriggerRepository(db).list_active_rules(
                "status_change", source_type, status
            )
            wf_repo = WorkflowRepository(db)
            for rule in rules:
                try:
                    wf = await wf_repo.get_active_by_name(rule.target_workflow)
                    if not wf or not wf.flow_definition:
                        logger.warning("触发流程不存在或未发布: %s", rule.target_workflow)
                        continue
                    inputs = _render_mapping(rule.param_mapping, params)
                    await run_and_record(wf, inputs, source_type=source_type)
                    triggered += 1
                except Exception:
                    logger.exception("触发流程执行失败: %s", rule.target_workflow)
    except Exception:
        logger.exception("触发规则查询失败: %s/%s", source_type, status)
    return triggered


# 后台触发任务引用集合（防垃圾回收），任务完成即移除
_bg_tasks: set[asyncio.Task[Any]] = set()


def fire_trigger(source_type: str, status: str, params: dict[str, Any]) -> None:
    """异步触发状态变更事件源：不阻塞调用方响应，保留任务引用防回收，失败只记日志。"""
    task = asyncio.create_task(trigger_dispatch(source_type, status, params))
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)


def get_flow_trigger(flow_definition: dict[str, Any] | None) -> dict[str, Any] | None:
    """提取流程触发配置：顶层 trigger → schedule 节点 → start 节点 data.trigger。"""
    if not isinstance(flow_definition, dict):
        return None
    trigger = flow_definition.get("trigger")
    if isinstance(trigger, dict):
        return trigger

    nodes = flow_definition.get("nodes") or []
    # 画布上的「定时任务」节点：作为触发器读取，不参与业务执行
    for node in nodes:
        data = node.get("data") if isinstance(node, dict) else None
        if not data or data.get("nodeType") != "schedule":
            continue
        cron = str(data.get("cron") or "").strip()
        if cron:
            return {
                "type": "schedule",
                "cron": cron,
                "enabled": bool(data.get("enabled", True)),
            }

    for node in nodes:
        data = node.get("data") if isinstance(node, dict) else None
        if data and data.get("nodeType") == "start":
            start_trigger = data.get("trigger")
            return start_trigger if isinstance(start_trigger, dict) else None
    return None


async def find_webhook_workflow(db: AsyncSession, path: str) -> Workflow | None:
    """按回调路径查找 webhook 触发的已发布流程（trigger.type=webhook 且 path 匹配）。"""
    for wf in await WorkflowRepository(db).list_active():
        trigger = get_flow_trigger(wf.flow_definition)
        if trigger and trigger.get("type") == "webhook" and trigger.get("path") == path:
            return wf
    return None


def _cron_field_match(pattern: str, value: int) -> bool:
    """匹配单个 cron 字段：支持 *、N、N-M、*/N、N-M/K、逗号列表。"""
    for part in pattern.split(","):
        part = part.strip()
        if part == "*":
            return True
        if "/" in part:
            base, _, step_text = part.partition("/")
            try:
                step = int(step_text)
            except ValueError:
                continue
            if base in ("", "*"):
                if value % step == 0:
                    return True
                continue
            lo_text, _, hi_text = base.partition("-")
            try:
                lo, hi = int(lo_text), int(hi_text or lo_text)
            except ValueError:
                continue
            if lo <= value <= hi and (value - lo) % step == 0:
                return True
            continue
        if "-" in part:
            lo_text, _, hi_text = part.partition("-")
            try:
                lo, hi = int(lo_text), int(hi_text)
            except ValueError:
                continue
            if lo <= value <= hi:
                return True
            continue
        try:
            if int(part) == value:
                return True
        except ValueError:
            continue
    return False


def _cron_matches(cron: str, now: datetime) -> bool:
    """判断 5 段标准 cron 是否命中当前时刻；croniter 优先，缺省用内置匹配器。"""
    if _croniter is not None:
        return bool(_croniter.match(cron, now))
    parts = cron.strip().split()
    if len(parts) != 5:
        return False
    dow = (now.weekday() + 1) % 7  # cron 星期：0=周日 … 6=周六
    for field, value in zip(
        parts, (now.minute, now.hour, now.day, now.month, dow), strict=True
    ):
        if not _cron_field_match(field, value):
            return False
    return True


async def _run_scheduled_flows() -> None:
    """扫一遍已发布流程，触发 cron 到期的定时流程；单流程失败只记日志不抛出。"""
    async with AsyncSessionLocal() as db:
        flows = await WorkflowRepository(db).list_active()
        for wf in flows:
            trigger = get_flow_trigger(wf.flow_definition)
            if not trigger or trigger.get("type") != "schedule":
                continue
            if trigger.get("enabled", True) is False:
                continue
            cron = (trigger.get("cron") or "").strip()
            now = datetime.now()
            if not cron or not _cron_matches(cron, now):
                continue
            # DB 层同分钟去重（多 worker 下内存 dict 失效）：本分钟内已执行则跳过
            minute_start = now.replace(second=0, microsecond=0)
            last = await WorkflowExecutionRepository(db).last_created_at(wf.id)
            if last and last >= minute_start:
                continue
            await run_and_record(wf, {}, source_type="schedule")
            logger.info("定时触发流程: %s (%s)", wf.name, cron)


async def schedule_loop() -> None:
    """后台扫描循环：每 60 秒检查一次所有已发布流程的 cron 是否到期。

    DB 未就绪时只记一条简短 warning（不刷完整堆栈），恢复后自动继续。
    """
    db_down = False
    while True:
        try:
            await _run_scheduled_flows()
            db_down = False
        except Exception as exc:
            if not db_down:
                logger.warning(
                    "定时扫描失败（可能数据库未就绪），%s 秒后重试: %s",
                    _SCHEDULE_POLL_SECONDS, exc,
                )
                db_down = True
        await asyncio.sleep(_SCHEDULE_POLL_SECONDS)
