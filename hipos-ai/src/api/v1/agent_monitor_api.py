"""智能体 API —— Agent 定义存 DB，执行状态存 agent_states 表。

GET  /api/v1/agent/monitor/agents      → Agent 分页列表（page/page_size，含实时指标）
POST /api/v1/agent/monitor/agents      → 创建 Agent
PUT  /api/v1/agent/monitor/agents/{id} → 更新 Agent
DELETE /api/v1/agent/monitor/agents/{id} → 删除 Agent
POST /api/v1/agent/monitor/agents/{id}/run  → 执行 Agent
POST /api/v1/agent/monitor/agents/{id}/stop → 停止 Agent
GET  /api/v1/agent/monitor/stats       → 总览统计
GET  /api/v1/agent/monitor/trends      → 性能趋势（7 日）
GET  /api/v1/agent/monitor/tools-usage → 工具调用频率
GET  /api/v1/agent/monitor/logs        → 最近执行记录
"""

import asyncio
import copy
import json
import logging
import re
import uuid as _uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.permissions import ToolPermissionValidator, build_tool_policy
from src.agent.react_agent import ReActAgent
from src.agent.tools import _ANALYSIS_TOOLS, _BUILTIN_TOOLS
from src.agent.workflow_executor import execute_workflow
from src.api.deps import (
    get_current_user,
    get_optional_user,
    subject_capability,
)
from src.core.guardrails import scan_injection
from src.core.pagination import paginate
from src.core.time_utils import start_of_today, utcnow
from src.crud.agent_config_repository import AgentConfigRepository
from src.crud.tool_execution_repository import count_tool_executions_by_tool
from src.gateway.enhanced import make_llm_call
from src.infra.database import AsyncSessionLocal, get_db
from src.models.agent_config import AgentConfig
from src.models.agent_state import AgentState
from src.models.token_usage import TokenUsage
from src.models.user import User
from src.schemas.agent_monitor import (
    CreateAgentRequest,
    RunAgentRequest,
    UpdateAgentRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agent/monitor", tags=["agent-monitor"])
_AUTH = Depends(get_optional_user)

# ── 运行中的后台任务 ────────────────────────────────────
_running_tasks: dict[str, asyncio.Task[Any]] = {}

# 每 (agent, user) 一把进程内锁：串行化「检查运行中 → 插入新状态」，防并发重复启动
_run_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _get_run_lock(agent_id: str, user_id: Any) -> asyncio.Lock:
    """按 (agent, user) 获取复用锁。"""
    key = (agent_id, str(user_id))
    lock = _run_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _run_locks[key] = lock
    return lock


async def _update_state(db: AsyncSession, task_id: str, **fields: Any) -> None:
    """按 task_id 更新 AgentState 字段并提交；记录不存在时静默跳过。"""
    state = (await db.execute(
        select(AgentState).where(AgentState.task_id == task_id)
    )).scalar_one_or_none()
    if not state:
        return
    for key, value in fields.items():
        setattr(state, key, value)
    await db.commit()


async def _count_token_usage(db: AsyncSession, *, since: datetime,
                             until: datetime | None = None,
                             endpoint_like: str | None = None) -> int:
    """统计 TokenUsage 记录数 —— 可选按 endpoint 子串和时间上界过滤。"""
    stmt = select(func.count(TokenUsage.id)).where(TokenUsage.created_at >= since)
    if until is not None:
        stmt = stmt.where(TokenUsage.created_at < until)
    if endpoint_like:
        stmt = stmt.where(TokenUsage.endpoint.like(endpoint_like))
    return (await db.execute(stmt)).scalar() or 0


async def _get_running_state(db: AsyncSession, agent_id: str, user_id: Any) -> AgentState | None:
    """查询指定 Agent 当前用户是否有运行中任务。

    startswith 会自动转义 agent_id 中的下划线，避免 SQL LIKE 通配符误匹配；
    limit(1) 防止历史数据重复时抛 MultipleResultsFound。
    """
    stmt = select(AgentState).where(
        AgentState.task_id.startswith(f"{agent_id}-"),
        AgentState.status == "running",
        AgentState.user_id == user_id,
    )
    return (await db.execute(stmt.limit(1))).scalar_one_or_none()


def _check_injection(text: str) -> None:
    """入口注入检测：任务描述直入 LLM（ReAct 内部无 guard），命中即 400。

    与 agent / chat 的入口扫描模式保持一致（此处仅 user_input 一个字段）。
    """
    scan = scan_injection(text)
    if not scan.passed:
        logger.warning("agent_monitor run 被拦截: %s", scan.message)
        raise HTTPException(status_code=400, detail=scan.message)


async def _run_agent_background(task_id: str, agent_config: AgentConfig,
                                user_input: str,
                                run_params: "RunAgentRequest | None" = None,
                                tool_validator: ToolPermissionValidator | None = None,
                                user_restricted: list[str] | None = None) -> None:
    """后台执行 Agent 任务：flow/ReAct 双路径 → 更新状态；失败置 error；结束清理任务表。

    运行/失败都走独立 session，避免与请求 session 的锁竞争。
    usage 下沉网关出口——ReAct 路径注入 make_llm_call（每次 LLM 调用经
    EnhancedGateway 写 token_usage，endpoint 携带 agent_id），flow 路径经
    execute_workflow usage_ctx 让节点网关按同 endpoint 记账；不再补写 total=0
    假记录，供监控 stats/trends 按 agent 聚合真实调用量/耗时。
    """
    model = (
        run_params.model if run_params and run_params.model else agent_config.model
    ) or "deepseek-v4-flash"
    # 深拷贝 flow_definition：注入 _input 到副本，避免污染请求 session 持有的 ORM dict 引用
    flow_def = copy.deepcopy(agent_config.flow_definition) if agent_config.flow_definition else None
    use_flow = bool(flow_def and flow_def.get("nodes"))
    # usage 出口归属：endpoint 携带 agent_id，供 stats/trends 按 agent 聚合
    usage_endpoint = f"/agent/run/{agent_config.agent_id}"
    try:
        async with AsyncSessionLocal() as _db:
            # 先取状态归属用户：usage 记账与状态更新都以该用户为所有者
            state = (await _db.execute(
                select(AgentState).where(AgentState.task_id == task_id)
            )).scalar_one_or_none()
            state_user_id = state.user_id if state else None
            if use_flow:
                assert flow_def is not None  # use_flow 蕴含 flow_def 非空
                flow_def["_input"] = user_input  # 注入用户输入到 context
                wf_result = await execute_workflow(
                    flow_def,
                    usage_ctx={"endpoint": usage_endpoint, "user_id": state_user_id},
                )
                result_text = (
                    wf_result.get("output", "")
                    or json.dumps(wf_result, ensure_ascii=False)
                )
                iterations = len(wf_result.get("steps", []))
            else:
                declared = (run_params.tools if run_params and run_params.tools is not None
                            else agent_config.tools)
                if user_restricted is None:
                    # 全量权限：有声明用声明（空声明→None 会变成全部工具，此处理解为声明即限制）
                    tools = declared or None
                else:
                    # 受限：声明工具 ∩ 权限；未声明/空声明 → 权限集本身（零权限→[] 杜绝越权）
                    tools = ([t for t in declared if t in user_restricted]
                             if declared else user_restricted)
                temperature = (
                    run_params.temperature
                    if run_params and run_params.temperature is not None
                    else 0.7
                )
                agent = ReActAgent(
                    model=model, allowed_tools=tools, temperature=temperature,
                    # 注入 llm_call → 每次 LLM 调用经 EnhancedGateway 出口写 token_usage
                    llm_call=make_llm_call(endpoint=usage_endpoint, user_id=state_user_id),
                    # 工具发起激活埋点归 source=agent（run 的 task_id 由 run() 透传）
                    tool_logging={"source": "agent", "user_id": state_user_id},
                )
                if run_params and run_params.max_iterations:
                    agent.max_iterations = run_params.max_iterations
                result_text, iterations, _ = await agent.run(
                    user_input=user_input, system_prompt=agent_config.description or "",
                    tool_validator=tool_validator, task_id=task_id)
            await _update_state(_db, task_id, status="completed",
                                result=result_text, iterations=iterations)
            await _db.commit()
    except Exception:
        logger.exception("Agent 执行失败: %s", task_id)
        try:
            async with AsyncSessionLocal() as _db2:
                await _update_state(_db2, task_id, status="failed", error="Agent 执行失败")
        except Exception:
            logger.exception("Agent 状态更新失败: %s", task_id)
    finally:
        _running_tasks.pop(task_id, None)


# ── 工具 ───────────────────────────────────────────────

_STATUS = {"running": ("运行中", "running"), "failed": ("错误", "error"),
           "completed": ("已完成", "idle"), "paused": ("暂停", "idle")}
_STATUS_L = {"running": "执行中", "completed": "已完成", "failed": "失败", "paused": "暂停"}

def _agent_dict(agent_config: AgentConfig) -> dict[str, Any]:
    """将 AgentConfig ORM 对象转换为前端展示字典。

    Args:
        agent_config: AgentConfig ORM 实例。

    Returns:
        dict: 包含 id/name/icon/description/tools/model/gradient 的字典。
    """
    return {"id": agent_config.agent_id, "code": agent_config.code or "",
            "name": agent_config.name, "icon": agent_config.icon,
            "description": agent_config.description or "", "tools": agent_config.tools or [],
            "model": agent_config.model or "deepseek-v4-flash",
            "gradient": agent_config.gradient or "#557fff,#0043ad",
            "flow_definition": agent_config.flow_definition}

# ── 列表 ──────────────────────────────────────────────

async def _today_stats(db: AsyncSession, agent_ids: list[str]) -> dict[str, dict[str, Any]]:
    """一次查询获取所有 Agent 的今日统计。

    agent 运行记账的 TokenUsage 其 endpoint 固定为 /agent/run/{agent_id}，
    据此用真实 agent_id 列表构造 endpoint 集合做比对（替代原先对 model 列的语义错误比较）。
    """
    if not agent_ids:
        return {}
    today = start_of_today()
    endpoints = [f"/agent/run/{aid}" for aid in agent_ids]
    rows = (await db.execute(
        select(
            TokenUsage.endpoint,
            func.count(),
            func.coalesce(func.sum(TokenUsage.total_tokens), 0),
            func.coalesce(func.avg(TokenUsage.duration_ms), 0),
        )
        .where(TokenUsage.endpoint.in_(endpoints), TokenUsage.created_at >= today)
        .group_by(TokenUsage.endpoint)
    )).all()
    result = {}
    for endpoint, calls, tokens, avg_lat in rows:
        aid = endpoint.rsplit("/", 1)[-1]
        result[aid] = {
            "calls": calls or 0,
            "tokens": int(tokens or 0),
            "avg_lat": int(avg_lat or 0),
        }
    return result


async def _latest_states(db: AsyncSession, agent_ids: list[str],
                         user_id: Any = None) -> dict[str, dict[str, Any]]:
    """一次查询获取每个 Agent 的最新执行状态和成功率（按用户隔离）。

    执行结果属个人数据，故按 user_id 过滤：只统计当前用户自己的执行记录，
    与 /logs、run、stop 的用户隔离语义一致；未登录（user_id=None）返回空。
    用 startswith(agent_id + "-") 过滤（自动转义 agent_id 中的下划线），
    替代原先 like("-%") 匹配不到任何 task_id 的死查询。
    """
    if not agent_ids or user_id is None:
        return {}
    conds = [AgentState.task_id.startswith(f"{aid}-") for aid in agent_ids]
    # 每个 agent 的最新一条执行记录（仅当前用户）
    rows = (await db.execute(
        select(AgentState.task_id, AgentState.status, AgentState.iterations,
               AgentState.result, AgentState.error, AgentState.created_at)
        .where(or_(*conds), AgentState.user_id == user_id)
        .order_by(AgentState.created_at.desc())
    )).all()

    by_agent: dict[str, list[Any]] = {}
    for r in rows:
        prefix = r[0].rsplit("-", 1)[0]
        by_agent.setdefault(prefix, []).append(r)

    result = {}
    for aid, states in by_agent.items():
        latest = states[0]
        total = len(states)
        done = sum(1 for s in states if s[1] == "completed")
        result[aid] = {"status": latest[1], "total": total,
                       "success_rate": round(done / total * 100, 1) if total else 0,
                       "latest_result": (latest[3] or latest[4] or "")[:100]}
    return result


@router.get("/agents")
async def agent_list(db: AsyncSession = Depends(get_db),
                     _user: User | None = _AUTH,
                     q: str = Query("", max_length=100),
                     page: int = Query(1, ge=1),
                     page_size: int = Query(10, ge=1, le=100)) -> dict[str, Any]:
    """GET /api/v1/agent/monitor/agents → Agent 分页列表（含今日调用量、成功率等实时指标）。

    q 非空时按名称/编号/描述/模型任一模糊过滤；响应为 {items,total,page,page_size,total_pages}
    分页结构，监控指标只对当页 items 计算。
    """
    items, total = await AgentConfigRepository(db).list_all(
        keyword=q, page=page, page_size=page_size
    )
    ids = [a.agent_id for a in items]
    stats = await _today_stats(db, ids)
    states = await _latest_states(db, ids, _user.id if _user else None)

    result = []
    for a in items:
        s = stats.get(a.agent_id, {})
        st = states.get(a.agent_id, {})
        label, kind = _STATUS.get(st.get("status", ""), ("空闲", "idle"))
        result.append({**_agent_dict(a),
                       "status": kind, "status_label": label,
                       "today_calls": s.get("calls", 0),
                       "today_tokens": s.get("tokens", 0),
                       "avg_latency_ms": s.get("avg_lat", 0),
                       "success_rate": st.get("success_rate", 0)})
    return paginate(result, total, page, page_size)


# ── CRUD ──────────────────────────────────────────────

@router.post("/agents", status_code=201)
async def create_agent(data: CreateAgentRequest, db: AsyncSession = Depends(get_db),
                       _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/agent/monitor/agents → 创建 Agent 定义（需登录）。

    Args:
        data: Agent 创建请求体（name/description/model/tools/icon/gradient）。
        db: 数据库异步会话。
        _user: 当前登录用户（必须登录，写端点不允许匿名）。

    Returns:
        dict: 新创建的 Agent 字典，状态码 201。
    """
    repo = AgentConfigRepository(db)
    agent_id = (
        re.sub(r'[^a-z0-9_]', '', data.name.lower().replace(" ", "_"))[:20]
        or f"a{_uuid.uuid4().hex[:6]}"
    )
    if await repo.get_by_agent_id(agent_id):
        raise HTTPException(status_code=409, detail="Agent ID 已存在")
    return _agent_dict(await repo.create({
        "agent_id": agent_id, "name": data.name, "icon": data.icon,
        "description": data.description, "tools": data.tools,
        "model": data.model, "gradient": data.gradient,
    }))


@router.put("/agents/{agent_id}")
async def update_agent(agent_id: str, data: UpdateAgentRequest, db: AsyncSession = Depends(get_db),
                       _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """PUT /api/v1/agent/monitor/agents/{agent_id} → 更新 Agent 定义（需登录）。

    exclude_unset 区分「未传」与「显式 null」：flow_definition 传 null 即切回
    ReAct 模式（清除流程定义），未传则保持原值。直接 setattr 以支持 None 赋值
    （Repository.update 过滤 None，无法表达「清除」语义）。

    Args:
        agent_id: Agent 唯一标识。
        data: 需要更新的字段（全部可选）。
        db: 数据库异步会话。
        _user: 当前登录用户（必须登录，写端点不允许匿名）。

    Returns:
        dict: 更新后的 Agent 字典，不存在则返回 404。

    Raises:
        HTTPException: 404 当 Agent 不存在时。
    """
    agent_config = await AgentConfigRepository(db).get_by_agent_id(agent_id)
    if not agent_config:
        raise HTTPException(status_code=404, detail="Agent 不存在")
    for key, value in data.model_dump(exclude_unset=True).items():
        if hasattr(agent_config, key):
            setattr(agent_config, key, value)
    await db.flush()
    return _agent_dict(agent_config)


@router.delete("/agents/{agent_id}")
async def delete_agent(agent_id: str, db: AsyncSession = Depends(get_db),
                       _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """DELETE /api/v1/agent/monitor/agents/{agent_id} → 删除 Agent 定义（需登录）。

    Args:
        agent_id: Agent 唯一标识。
        db: 数据库异步会话。
        _user: 当前登录用户（必须登录，写端点不允许匿名）。

    Returns:
        dict: {"deleted": True, "id": agent_id}，不存在则返回 404。

    Raises:
        HTTPException: 404 当 Agent 不存在时。
    """
    if not await AgentConfigRepository(db).delete(agent_id):
        raise HTTPException(status_code=404, detail="Agent 不存在")
    return {"deleted": True, "id": agent_id}


# ── 统计 / 日志 / 趋势 ────────────────────────────────

@router.get("/stats")
async def agent_stats(db: AsyncSession = Depends(get_db),
                      _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/agent/monitor/stats → 总览统计（今日 Agent 运行数/活跃
    Agent/平均耗时/总 Token）。

    指标仅统计 agent run 记账记录（endpoint 前缀 /agent/run/），与聊天等其它调用隔离。
    """
    today = start_of_today()
    active = (await db.execute(
        select(func.count(func.distinct(TokenUsage.endpoint)))
        .where(TokenUsage.created_at >= today, TokenUsage.endpoint.like("/agent/run/%"))
    )).scalar() or 0
    today_calls = await _count_token_usage(db, since=today, endpoint_like="/agent/run/%")
    avg_lat = int((await db.execute(
        select(func.coalesce(func.avg(TokenUsage.duration_ms), 0))
        .where(TokenUsage.created_at >= today, TokenUsage.endpoint.like("/agent/run/%"))
    )).scalar() or 0)
    total_tokens = int((await db.execute(
        select(func.coalesce(func.sum(TokenUsage.total_tokens), 0))
        .where(TokenUsage.created_at >= today, TokenUsage.endpoint.like("/agent/run/%"))
    )).scalar() or 0)
    # active=0 是合法值（今日无 Agent 运行），不做 fallback 掩盖
    return {"active_agents": active,
            "today_calls": today_calls, "avg_latency_ms": avg_lat, "total_tokens": total_tokens}


@router.get("/logs")
async def agent_logs(db: AsyncSession = Depends(get_db),
                     _user: User | None = _AUTH,
                     limit: int = Query(10, ge=1, le=50)) -> list[dict[str, Any]] | None:
    """GET /api/v1/agent/monitor/logs → 当前用户的最近执行记录（按用户隔离）。

    AgentState 有 user_id，故只返回当前用户自己的执行记录，未登录返回空列表。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（可选）。
        limit: 返回条数，默认 10，范围 1-50。
    """
    if _user is None:
        return []
    states = (await db.execute(
        select(AgentState).where(AgentState.user_id == _user.id)
        .order_by(AgentState.created_at.desc()).limit(limit)
    )).scalars().all()
    if states:
        return [{"id": str(s.id), "task_id": s.task_id, "status": s.status,
                 "status_label": _STATUS_L.get(s.status or "", s.status or ""),
                 "iterations": s.iterations, "result": (s.result or s.error or "")[:100],
                 "created_at": s.created_at.isoformat() if s.created_at else "",
                 "agent": (s.task_id or "?").split("-")[0]}
                for s in states]
    return None


@router.get("/trends")
async def agent_trends(db: AsyncSession = Depends(get_db),
                       _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/agent/monitor/trends → 性能趋势（近 7 日每日 Agent 调用量）。"""
    now = utcnow()
    days = []
    for i in range(6, -1, -1):
        ds = (now - timedelta(days=i)).replace(hour=0, minute=0, second=0, microsecond=0)
        de = ds + timedelta(days=1)
        days.append({"date": ds.strftime("%m-%d"),
                     "calls": await _count_token_usage(
                         db, since=ds, until=de, endpoint_like="/agent/run/%"
                     )})
    return {"daily": days}


@router.get("/tools-usage")
async def agent_tools_usage(db: AsyncSession = Depends(get_db),
                            _user: User | None = _AUTH) -> list[dict[str, Any]]:
    """GET /api/v1/agent/monitor/tools-usage → 工具调用频率（今日真实计数）。

    ReAct 工具发起激活即落 tool_executions（source 覆盖 agent/chat/workflow），
    此处按 tool_name 分组计当日激活数转真（不再恒 0）。工具清单 = 内置 + 分析工具
    合并（前端依赖该列表渲染调用分布，含今日零调用项）；按调用量倒序——前端以首项
    today_calls 为柱宽基准，最大值必须排首才能正确缩放各柱。
    """
    today = start_of_today()
    counts = await count_tool_executions_by_tool(db, since=today)
    catalog = [{"name": t.name, "description": t.description}
               for t in (*_BUILTIN_TOOLS, *_ANALYSIS_TOOLS)]
    items = [{**c, "today_calls": counts.get(c["name"], 0)} for c in catalog]
    return sorted(items, key=lambda t: t["today_calls"], reverse=True)


# ── 执行 / 停止 ───────────────────────────────────────

@router.post("/agents/{agent_id}/run")
async def run_agent_task(agent_id: str, data: RunAgentRequest,
                          raw: Request,
                          db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/agent/monitor/agents/{agent_id}/run → 异步执行 Agent 任务。

    请求体传参（前端发 JSON body，query 参数会恒 400）。启动后台协程执行
    ReAct Agent，通过 AgentState 表追踪执行状态。
    同一用户对同一 Agent 同时最多运行一个任务；运行状态按 user_id 隔离。

    Args:
        agent_id: Agent 唯一标识。
        data: 执行请求体（user_input 必填；tools/model/temperature/max_iterations 覆盖默认值）。
        raw: 原始请求（读认证时推导的 capability，供工具受限集过滤）。
        db: 数据库异步会话。
        user: 当前登录用户（需要认证）。

    Returns:
        dict: {"task_id": ..., "status": "started"}。

    Raises:
        HTTPException: 404 当 Agent 不存在时；400 当 user_input 为空或含注入
        内容时；409 当已有运行中任务时。
    """
    agent_config = await AgentConfigRepository(db).get_by_agent_id(agent_id)
    if not agent_config:
        raise HTTPException(status_code=404, detail="Agent 不存在")
    if not data.user_input or not data.user_input.strip():
        raise HTTPException(status_code=400, detail="请输入任务描述")
    _check_injection(data.user_input)

    # 工具权限委派：按主体 capability 受限工具集 + 运行时校验器
    validator, restricted = build_tool_policy(subject_capability(raw, user))

    # 进程内锁串行化「检查运行中 → 插入新状态」，防并发重复启动（进程内锁，不依赖 DB）
    async with _get_run_lock(agent_id, user.id):
        if await _get_running_state(db, agent_id, user.id):
            raise HTTPException(status_code=409, detail="该智能体正在运行中")

        task_id = f"{agent_id}-{_uuid.uuid4().hex[:8]}"
        db.add(AgentState(user_id=user.id, task_id=task_id, status="running", iterations=0))
        await db.commit()

        _running_tasks[task_id] = asyncio.create_task(
            _run_agent_background(task_id, agent_config, data.user_input.strip(), data,
                                  tool_validator=validator, user_restricted=restricted)
        )
    return {"task_id": task_id, "status": "started"}


@router.post("/agents/{agent_id}/stop")
async def stop_agent_task(agent_id: str, db: AsyncSession = Depends(get_db),
                           user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/agent/monitor/agents/{agent_id}/stop → 停止自己运行中的 Agent 任务。

    将 State 标记为 paused 并尝试取消后台协程。运行状态按 user_id 隔离，
    只能停止自己的任务（他人的运行任务不暴露，返回 404）。

    Args:
        agent_id: Agent 唯一标识。
        db: 数据库异步会话。
        user: 当前登录用户（需要认证）。

    Returns:
        dict: {"status": "stopped"}。

    Raises:
        HTTPException: 404 当没有属于自己的运行中 Agent 任务时。
    """
    state = await _get_running_state(db, agent_id, user.id)
    if not state:
        raise HTTPException(status_code=404, detail="没有正在运行的 Agent 任务")

    state.status = "paused"
    await db.commit()

    # 尝试取消后台协程
    task = _running_tasks.get(state.task_id)
    if task and not task.done():
        task.cancel()
        _running_tasks.pop(state.task_id, None)

    return {"status": "stopped"}
