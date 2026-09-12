"""对话 API —— SSE 流式端点。

POST /api/v1/chat          → SSE 流式对话
POST /api/v1/chat/generate → 一次性非流式对话
GET  /api/v1/chat/cache-stats → 语义缓存统计

核心流程（chat_stream / chat_generate）：
    构建消息 → 注入技能 → 内容审查 → 智能路由 → 调用模型 → 持久化
业务逻辑在 src/services/chat_service.py，本模块只做认证、SSE 展示与端点编排。
"""

import asyncio
import json
import logging
import shutil
import time
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from src.api.deps import get_current_user, require_scope
from src.core.upload_config import UPLOAD_DIR
from src.gateway.enhanced import EnhancedGateway
from src.gateway.semantic_cache import cache
from src.infra.database import get_db
from src.models.user import User
from src.schemas.chat import ChatRequest, ChatResponse
from src.services.chat_service import (
    _budget_inject_text,
    _conversation_uuid,
    _is_reasoner_model,
    budget_over_message,
    log_and_audit,
    log_route_decision,
    persist,
    run_agent_chat,
    session_budget_state,
    setup_request,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])
_AUTH = Depends(get_current_user)

# 推理档模型（deepseek-v4 系 / o1/o3/o4 等）把 max_tokens 计入「推理 + 正文」合计预算：重推理问题的
# reasoning_content 会吃满网关默认 4096，正文 0 token、流仍正常 [DONE] 收尾（表现为「思考后无
# 正文」且无报错）。客户端未显式指定时给推理档默认提到 schema 上限 8192，为正文留余量；
# 非推理档传 None 走网关默认 4096（行为不变）。
REASONER_PLAIN_MAX_TOKENS = 8192


# ═══════════════════════════════════════════════════════════
#  SSE 工具
# ═══════════════════════════════════════════════════════════

def _sse_chunk(
    chunk_id: str,
    delta: str,
    finish_reason: str | None = None,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造一个 SSE data 行（OpenAI 兼容 chunk 格式）。

    Args:
        chunk_id: chunk 的唯一 ID。
        delta: 内容增量。
        finish_reason: 结束原因（如 "stop"），None 表示未结束。
        usage: token 用量信息。

    Returns:
        dict: {"data": JSON 序列化的 chunk 字符串}。
    """
    choice = {
        "index": 0,
        "delta": {"content": delta},
        "finish_reason": finish_reason,
    }
    body: dict[str, Any] = {
        "id": chunk_id,
        "object": "chat.completion.chunk",
        "choices": [choice],
    }
    if usage:
        body["usage"] = usage
    return {"data": json.dumps(body, ensure_ascii=False)}


def _budget_sse(budget: dict[str, Any]) -> dict[str, Any]:
    """构造预算状态 SSE data 行（type=budget）——会话成本角标数据源。

    仅预算启用时随流下发一次（本回合结束后），前端解析更新"已用/上限"累计；
    无 type 字段的 content chunk / tool 事件等既有格式不受影响。
    """
    body: dict[str, Any] = {
        "type": "budget", "enabled": True, "used": budget.get("used", 0.0),
        "limit": budget.get("limit", 0.0), "remaining": budget.get("remaining", 0.0),
        "over_limit": bool(budget.get("over_limit", False)),
        "warn": bool(budget.get("warn", False)),
    }
    return {"data": json.dumps(body, ensure_ascii=False)}


def _sse_event(ev_type: str, seq: int, **payload: Any) -> dict[str, Any]:
    """构造非 content 类 SSE data 行（tool_call / tool_result / artifact）。

    Args:
        ev_type: 事件类型。
        seq: 递增序号。
        **payload: 事件负载字段（tool 名 / 参数 / 结果 / 文件名）。

    Returns:
        dict: {"data": JSON 序列化的事件字符串}，与 _sse_chunk 同格式。
    """
    body: dict[str, Any] = {"type": ev_type, "seq": seq}
    body.update(payload)
    return {"data": json.dumps(body, ensure_ascii=False)}


def _sse_response(
    generator: AsyncGenerator[dict[str, Any], None],
) -> EventSourceResponse:
    """构造 SSE 响应：挂 Cache-Control: no-transform（RFC 7234 §5.2.2.4）。

    前端 dev 代理（Umi utoopack 在代理前硬挂 compression）对 Accept-Encoding: gzip
    的 text/event-stream 默认压缩——gzip 攒完整响应才 flush，SSE 被整段缓冲到尾、
    逐字流消失（表现为「思考+正文全部内容到齐后一次性渲染」）。no-transform 令压缩
    中间件放行（compression 的 shouldTransform 对其返回 false），保持逐 chunk 透传。
    """
    return EventSourceResponse(
        generator, headers={"Cache-Control": "no-transform"}
    )


def _agent_trace_events(
    trace: list[dict[str, Any]], artifacts: list[str], artifact_base_url: str = "",
    start_seq: int = 0,
) -> list[dict[str, Any]]:
    """把 ReAct 轨迹 + 产物转换为 SSE 事件列表（tool_call / tool_result / artifact）。

    Args:
        trace: ReActAgent.run 返回的步骤轨迹。
        artifacts: 工作区产物文件名列表。
        artifact_base_url: 产物持久化目录的 URL 前缀（如 /uploads/analysis/u1/abc），
            为空时 artifact 事件不带 url（测试/user 缺失场景）。
        start_seq: seq 起始序号（实时逐步派发时传当前计数，保证跨事件唯一）。

    Returns:
        list[dict]: 已构造的 SSE 事件（每事件带递增 seq 序号；结果截断 500 字符）。
    """
    events: list[dict[str, Any]] = []
    seq = start_seq
    for step in trace:
        if step.get("action") == "tool_call":
            seq += 1
            events.append(_sse_event(
                "tool_call", seq,
                tool=step.get("tool", ""),
                arguments=step.get("args", {}),
            ))
        elif step.get("action") == "tool_result":
            seq += 1
            events.append(_sse_event(
                "tool_result", seq,
                tool=step.get("tool", ""),
                result=(step.get("result") or "")[:500],
            ))
        elif step.get("action") == "think":
            seq += 1
            events.append(_sse_event(
                "think", seq, text=step.get("detail", ""),
            ))
    for name in artifacts:
        seq += 1
        url = f"{artifact_base_url}/{name}" if artifact_base_url else ""
        events.append(_sse_event("artifact", seq, filename=name, url=url))
    return events


def _agent_persist_payload(
    trace: list[dict[str, Any]], artifacts: list[str], artifact_base_url: str = "",
) -> tuple[str, list[dict[str, Any]]]:
    """把 ReAct 轨迹转为持久化思考/步骤（对齐前端 AgentStep 字段）。

    与前端约定一致：think 步骤不进 steps，detail 文本拼入 think_content；
    tool_call/tool_result/artifact 归一为 seq 递增的步骤，产物附带可访问 url。

    Args:
        trace: ReActAgent.run 返回的轨迹步骤。
        artifacts: 工作区产物文件名列表。
        artifact_base_url: 产物持久化 URL 前缀（为空时不带有效 url）。

    Returns:
        tuple: (think_content, steps)。
    """
    think_parts: list[str] = []
    steps: list[dict[str, Any]] = []
    seq = 0
    for step in trace:
        action = step.get("action")
        if action == "think":
            detail = step.get("detail") or ""
            if detail:
                think_parts.append(detail)
        elif action in ("tool_call", "tool_result"):
            seq += 1
            item: dict[str, Any] = {
                "seq": seq, "action": action, "tool": step.get("tool", ""),
            }
            if action == "tool_call":
                item["args"] = step.get("args") or {}
            else:
                item["result"] = step.get("result") or ""
            steps.append(item)
    for name in artifacts:
        seq += 1
        steps.append({
            "seq": seq, "action": "tool_result", "tool": "",
            "artifact": name, "url": f"{artifact_base_url}/{name}",
        })
    return "\n".join(think_parts), steps


def _persist_artifacts(
    workspace: Path | None, artifacts: list[str], user: User | None,
) -> str:
    """把临时工作区产物复制到持久目录（uploads/analysis/{user_id}/{artifact_id}/）。

    复用 /uploads 静态服务暴露（与 documents 同模型）；产物目录含随机 artifact_id
    不可枚举——演示级防护，如需强鉴权应改专用鉴权端点。

    Args:
        workspace: 临时工作区路径，None 时跳过。
        artifacts: 产物文件名列表。
        user: 当前用户，None 时不持久化（测试场景）。

    Returns:
        str: 产物 URL 前缀（如 /uploads/analysis/u1/abc）；未持久化时返回空串。
    """
    if not workspace or not artifacts or user is None:
        return ""
    artifact_id = str(uuid.uuid4())
    persist_dir = UPLOAD_DIR / "analysis" / str(user.id) / artifact_id
    try:
        persist_dir.mkdir(parents=True, exist_ok=True)
        for name in artifacts:
            src = Path(workspace) / name
            if src.is_file():
                shutil.copy2(src, persist_dir / name)
        return f"/uploads/analysis/{user.id}/{artifact_id}"
    except Exception:
        logger.exception("artifact 持久化失败")
        return ""


async def _agent_drain_events(
    events_q: asyncio.Queue[dict[str, Any]], task: asyncio.Task[Any],
) -> AsyncGenerator[dict[str, Any], None]:
    """实时消费 ReAct 轨迹事件队列：有事件立即 yield，无事件等 task 或新事件任一完成。

    用于 Agent 模式逐步派发工具轨迹（打字机式显示）。task 完成后排空残留事件。

    Args:
        events_q: 轨迹事件队列（run_agent_chat 的 on_step 回调实时入队）。
        task: run_agent_chat 后台任务。

    Yields:
        dict: 队列中的 SSE 事件行。
    """
    while not task.done():
        # 先排空当前积压
        while True:
            try:
                yield events_q.get_nowait()
            except asyncio.QueueEmpty:
                break
        get_task = asyncio.create_task(events_q.get())
        done, _ = await asyncio.wait(
            {task, get_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if get_task in done:
            yield get_task.result()
        else:
            # task 已完成但无新事件 → 取消悬空 get，避免泄漏
            get_task.cancel()
            await asyncio.gather(get_task, return_exceptions=True)
    while True:
        try:
            yield events_q.get_nowait()
        except asyncio.QueueEmpty:
            break


async def _agent_event_stream(
    request: ChatRequest, db: AsyncSession, user: User, user_text: str,
    model: str, chunk_id: str, budget: dict[str, Any] | None = None,
) -> AsyncGenerator[dict[str, Any], None]:
    """Agent 模式 SSE 事件流：正文 content 与轨迹事件实时交织 → 产物 → persist → [DONE]。

    独立生成器便于单测；agent_mode=False 时不被调用，纯 LLM 路径字节不变。
    content 事件（正文全程叙述）与 think/tool 事件共用事件队列、按真实时序入队：
    模型每产出一个 content 增量经 on_content 回调立即下行（正文逐字出现）；reasoner
    每轮 reasoning_content 增量经 on_reasoning_delta 以 think 事件边生成边下行（思考区
    逐字出现，ReActAgent 轮末不再活发整块 reasoning）；工具动作由 ReActAgent 轮末经
    on_step 派发。工具轮的过程旁白已随正文实时下行，轮末判定为工具轮时补发 content_reset
    事件清空正文区（type=content_reset，无正文负载；思考轨迹不动）。任务结束不再整段重发正文。
    产物复制到持久目录后，临时工作区在流结束（含异常）后清理。

    Args:
        request: 聊天请求。
        db: 数据库会话。
        user: 当前登录用户。
        user_text: 用户输入文本（持久化用）。
        model: 路由选中的模型名。
        chunk_id: SSE chunk 前缀。

    Yields:
        dict: SSE 事件行。
    """
    workspace: Path | None = None
    task: asyncio.Task[Any] | None = None
    events_q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
    # 思考耗时打点（持久化在流末无法回算，须在回调里实时打点；对齐前端「请求开始→首个可见
    # 产出」口径）：起拍在流入口（reasoner 静默 prefill 计入思考）；thought_seen 记录是否
    # 产出过思考（think 步 / reasoning 增量）——首个非思考产出（正文增量/工具步）仅在
    # thought_seen 时才止拍，正文先行、全程无思考的路径 think_seconds 恒 None（不编造）。
    request_started = time.monotonic()
    thought_seen = False
    think_seconds: float | None = None
    try:
        events_seq = 0
        body_dirty = False  # 自上次清空后是否有正文增量流入（工具轮旁白需撤）

        async def _on_step(step: dict[str, Any]) -> None:
            """单步 ReAct 轨迹实时派发（不补合成思考文案，思考区只展示真实推理段）。"""
            nonlocal events_seq, thought_seen, think_seconds, body_dirty
            action = step.get("action")
            if action == "think":
                if not thought_seen:
                    thought_seen = True
            elif action in ("tool_call", "tool_result"):
                # 首个非思考产出：仅当此前见过思考才止拍（正文先行无思考不编造）
                if thought_seen and think_seconds is None:
                    think_seconds = time.monotonic() - request_started
            for ev in _agent_trace_events([step], [], start_seq=events_seq):
                events_seq += 1
                await events_q.put(ev)
            # 工具轮判定（tool_call 步即轮末判定点，轮类型增量到达时无法预知）：该轮模型
            # 叙述已作正文实时下行，补发清空事件撤掉正文区的过程旁白（真实推理/工具轨迹
            # 仍在思考区，不丢信息）；最终结论随后在干净正文上逐字出现，打字机效果不受损。
            # 放在工具事件之后：此刻 steps 已非空，无 reasoning 路径清空不会瞬时误挂等待面板。
            if action == "tool_call" and body_dirty:
                body_dirty = False
                events_seq += 1
                await events_q.put(_sse_event("content_reset", events_seq))

        async def _on_content(delta: str) -> None:
            """正文内容增量实时下行：前端正文区随生成逐字出现，与轨迹事件按序交织。"""
            nonlocal think_seconds, body_dirty
            if delta and thought_seen and think_seconds is None:
                think_seconds = time.monotonic() - request_started
            if delta:
                body_dirty = True
            await events_q.put(_sse_chunk(chunk_id, delta))

        async def _on_reasoning_delta(delta: str) -> None:
            """reasoner 推理增量实时下行：每轮 reasoning_content 边生成边以 think 事件
            入队（前端累积进思考区随生成逐字出现，不攒轮末整块闪现）。seq 对齐 _on_step
            递增语义（第 N 条事件 seq=N），事件形状与轨迹 think 事件一致。"""
            nonlocal events_seq, thought_seen
            if not thought_seen:
                thought_seen = True
            events_seq += 1
            await events_q.put(_sse_event("think", events_seq, text=delta))

        task = asyncio.create_task(
            run_agent_chat(
                request, db, model, user,
                on_step=_on_step, on_content=_on_content,
                on_reasoning_delta=_on_reasoning_delta,
            )
        )
        async for ev in _agent_drain_events(events_q, task):
            yield ev

        answer, trace, workspace, artifacts = task.result()
        artifact_base_url = _persist_artifacts(workspace, artifacts, user)
        # 工具/正文事件已实时派发，此处只补产物事件（空 trace 不产生工具事件），seq 延续递增
        for ev in _agent_trace_events([], artifacts, artifact_base_url, start_seq=events_seq):
            yield ev
        if request.conversation_id and answer:
            # 轨迹随回复一并持久化，重开对话后可还原思考块与工具步骤
            think_content, steps = _agent_persist_payload(trace, artifacts, artifact_base_url)
            await persist(
                db, request.conversation_id, user, user_text, answer,
                think_content, steps,
                attachments=request.attachments,
                model=model, agent="analysis",
                think_seconds=think_seconds,
            )
        # 预算回传：agent 会话各轮 LLM 调用成本已随记账行落会话（同 db 会话可见），
        # 流结束前刷新累计下发 budget 事件一次（角标数据源）
        if budget:
            budget_resp = await session_budget_state(
                db, request.conversation_id, user.id
            )
            if budget_resp:
                yield _budget_sse(budget_resp)
        yield _sse_chunk(chunk_id, "", finish_reason="stop")
        yield {"data": "[DONE]"}
    except Exception:
        logger.exception("agent 模式对话异常")
        yield _sse_chunk(chunk_id, "数据分析执行失败，请重试")
    finally:
        if task is not None and not task.done():
            task.cancel()
        if workspace is not None:
            shutil.rmtree(workspace, ignore_errors=True)


# ═══════════════════════════════════════════════════════════
#  端点
# ═══════════════════════════════════════════════════════════

@router.post("/generate")
async def chat_generate(
    request: ChatRequest,
    http_req: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_scope("chat", "write")),
) -> ChatResponse:
    """一次性（非流式）对话端点。需登录（写端点不允许匿名）。

    Args:
        request: 聊天请求体（messages, model, temperature 等）。
        http_req: FastAPI Request 对象（用于获取客户端 IP）。
        db: 数据库会话。
        user: 当前登录用户。

    Returns:
        ChatResponse: {role, content, reasoning_content, budget}。
    """
    # ── 预算门禁：超限直接返回固定文案，不调模型（不产生新成本）──
    conv_uuid = _conversation_uuid(request.conversation_id)
    budget = await session_budget_state(db, request.conversation_id, user.id)
    if budget and budget["over_limit"]:
        # pydantic Field(None) 默认值 mypy 未识别（与语义缓存命中分支同因）
        return ChatResponse(  # type: ignore[call-arg]
            role="assistant", content=budget_over_message(budget), budget=budget
        )

    # ── 预处理管线：构建 + 注入 + 审查 + 路由 ──
    messages, user_text, model, routing_info = await setup_request(
        request, db, request.model, user
    )
    # 预算启用时每轮把「已用/上限/剩余」注入系统提示（预算将尽自动带收尾指示）
    budget_note = _budget_inject_text(budget) if budget else None
    if budget_note:
        messages = messages[:]
        messages.insert(len(messages) - 1, {"role": "system", "content": budget_note})

    # ── 语义缓存检查（命中不调模型，仍需审计路由决策）──
    cached = cache.get(str(user.id), messages, model)
    if cached:
        await log_and_audit(
            db,
            http_req.client.host if http_req.client else None,
            user,
            model,
            "/chat/generate",
            {},
            0,
            routing_info,
        )
        # pydantic Field(None) 默认值 mypy 未识别
        return ChatResponse(role="assistant", content=cached)  # type: ignore[call-arg]

    # ── 调用模型（usage 由 EnhancedGateway 出口统一写，此处只审计）──
    client_ip = http_req.client.host if http_req.client else None
    try:
        result = await EnhancedGateway(
            db=db, endpoint="/chat/generate", user_id=user.id, ip_address=client_ip,
            conversation_id=conv_uuid,
        ).generate(
            messages=messages,
            model=model,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )
    except Exception:
        logger.exception("模型调用失败")
        raise HTTPException(
            status_code=500, detail="模型调用失败，请稍后重试"
        ) from None

    content = result.get("content", "")

    # ── 写后处理：路由审计（usage 已在网关出口记）──
    await log_route_decision(db, client_ip, user, routing_info)

    # ── 缓存 + 持久化 ──
    if content and not request.conversation_id:
        cache.set(str(user.id), messages, model, content)
    if request.conversation_id and content:
        await persist(
            db,
            request.conversation_id,
            user,
            user_text,
            content,
            think_content=result.get("reasoning_content"),
            model=model,
        )

    # ── 预算回传：本回合成本已记账（log_route_decision 已 commit），累计含当回合 ──
    budget_resp = await session_budget_state(
        db, request.conversation_id, user.id
    ) if budget else None

    return ChatResponse(
        role=result.get("role", "assistant"),
        content=content,
        reasoning_content=result.get("reasoning_content"),
        budget=budget_resp,
    )


@router.post("")
async def chat_stream(
    request: ChatRequest,
    http_req: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_scope("chat", "write")),
) -> EventSourceResponse:
    """SSE 流式对话端点。需登录（写端点不允许匿名）。

    通过 EventSourceResponse 以 text/event-stream 推送逐 token 生成结果。
    每个 chunk 为 OpenAI 兼容格式的 JSON data 行，以 event: [DONE] 结束。

    Args:
        request: 聊天请求体。
        http_req: FastAPI Request。
        db: 数据库会话。
        user: 当前登录用户。

    Returns:
        EventSourceResponse: SSE 流式响应。
    """
    request_id = str(uuid.uuid4())
    chunk_id = f"chatcmpl-{request_id[:8]}"

    # ── 预算门禁：超限不调模型，直接下发固定文案 + budget 事件（含 agent 模式）──
    conv_uuid = _conversation_uuid(request.conversation_id)
    budget = await session_budget_state(db, request.conversation_id, user.id)
    if budget and budget["over_limit"]:
        async def over_limit_stream() -> AsyncGenerator[dict[str, Any], None]:
            """预算超限响应：固定文案 + budget 状态 + stop + [DONE]。"""
            yield _sse_chunk(chunk_id, budget_over_message(budget))
            yield _budget_sse(budget)
            yield _sse_chunk(chunk_id, "", finish_reason="stop")
            yield {"data": "[DONE]"}

        return _sse_response(over_limit_stream())

    # ── 预处理管线 ──
    messages, user_text, model, routing_info = await setup_request(
        request, db, request.model, user
    )
    budget_note = _budget_inject_text(budget) if budget else None

    client_ip = http_req.client.host if http_req.client else None
    gateway = EnhancedGateway(
        db=db, endpoint="/chat", user_id=user.id, ip_address=client_ip,
        conversation_id=conv_uuid,
    )

    async def event_stream() -> AsyncGenerator[dict[str, Any], None]:
        """SSE 事件生成器：逐 token 推送 + 结束时持久化。"""
        full_content = ""
        full_reasoning = ""
        usage_info = None
        had_reasoning = False
        # 思考耗时打点（对齐前端实时钟「请求开始→首个可见产出」）：起拍在流入口——reasoner
        # 发完请求后有 7-19s 无 chunk 的静默 prefill，须把它计入「思考」；首个 content 止拍。
        # had_reasoning 门控保留：无 reasoning 的模型（V3/generate）不记，think_seconds 恒 None。
        request_started = time.monotonic()
        think_seconds: float | None = None

        # ── Agent 模式：ReAct 工具循环 + 轨迹事件（不走纯 LLM 流）──
        if request.agent_mode:
            async for ev in _agent_event_stream(
                request, db, user, user_text, model, chunk_id, budget=budget,
            ):
                yield ev
            return

        # ── 语义缓存命中：回放完整内容，不调模型（记录审计）──
        cached = cache.get(str(user.id), messages, model)
        if cached:
            await log_and_audit(
                db,
                http_req.client.host if http_req.client else None,
                user,
                model,
                "/chat",
                {},
                0,
                routing_info,
            )
            yield _sse_chunk(chunk_id, cached)
            yield _sse_chunk(chunk_id, "", finish_reason="stop")
            yield {"data": "[DONE]"}
            return

        try:
            # ── 逐 chunk 流式推送（预算启用时给 LLM 的消息注入成本行；缓存键仍用原始 messages）──
            stream_msgs = messages
            if budget_note:
                stream_msgs = messages[:]
                stream_msgs.insert(
                    len(stream_msgs) - 1, {"role": "system", "content": budget_note}
                )
            async for chunk in gateway.stream(
                messages=stream_msgs,
                model=model,
                temperature=request.temperature,
                max_tokens=request.max_tokens
                or (
                    REASONER_PLAIN_MAX_TOKENS
                    if _is_reasoner_model(model)
                    else None
                ),
            ):
                kind = chunk.get("type")
                # 推理内容：首个 chunk 用 <think> 开标签，后续增量原样透传
                # （逐条加会得到 <think>我<think>正在… 的嵌套脏流，前端正则只认首个闭合）
                if kind == "reasoning":
                    reasoning_delta = chunk.get("delta", "")
                    # 原样累积（不带 <think> 标签），随 persist 落 think_content，
                    # 刷新历史后还原思考块（与 agent 路径持久化语义一致）
                    full_reasoning += reasoning_delta
                    # 首个 reasoning 增量只置 had_reasoning 门控（起拍已在流入口，
                    # 静默 prefill 计入思考耗时，不在此刻另起拍）
                    prefix = "<think>" if not had_reasoning else ""
                    had_reasoning = True
                    yield _sse_chunk(chunk_id, f"{prefix}{reasoning_delta}")
                # 文本内容：推理结束后插入 </think> 关闭标签
                elif kind == "content":
                    delta = chunk.get("delta", "")
                    full_content += delta
                    if had_reasoning:
                        # 首个可见产出 → 止拍（起拍在流入口含静默 prefill；须在翻转前取差）
                        think_seconds = time.monotonic() - request_started
                        delta = f"</think>{delta}"
                        had_reasoning = False
                    yield _sse_chunk(chunk_id, delta)
                # 流结束信号（done chunk），提取 usage
                elif kind == "done":
                    usage_info = chunk.get("usage")
                # 上游错误（如模型未注册）→ 不透出内部细节，以普通文本展示通用错误消息
                elif kind == "error":
                    yield _sse_chunk(chunk_id, "模型调用失败，请稍后重试")
                    return

            # ── [DONE] 之前的异步处理：审计 + 持久化 ──
            #  放在 [DONE] 之前确保失败不会破坏流格式，客户端已收到完整内容
            #  usage 已由 EnhancedGateway 出口统一记，此处只写路由审计
            await log_route_decision(db, client_ip, user, routing_info)
            if request.conversation_id and full_content:
                await persist(
                    db,
                    request.conversation_id,
                    user,
                    user_text,
                    full_content,
                    think_content=full_reasoning or None,
                    model=model,
                    think_seconds=think_seconds,
                )

            # ── 语义缓存写入（仅独立对话，避免与会话历史上下文冲突）──
            if full_content and not request.conversation_id:
                cache.set(str(user.id), messages, model, full_content)

            # ── 预算回传：本回合成本已在网关出口记账（同会话可见），
            #    刷新累计含当回合后以 budget 事件下发一次（角标数据源）──
            if budget:
                budget_resp = await session_budget_state(
                    db, request.conversation_id, user.id
                )
                if budget_resp:
                    yield _budget_sse(budget_resp)

            # ── 发送 stop chunk + [DONE] 标记 ──
            yield _sse_chunk(
                chunk_id, "", finish_reason="stop", usage=usage_info
            )
            yield {"data": "[DONE]"}

        except Exception:
            logger.exception("流式对话异常")
            yield _sse_chunk(chunk_id, "服务器内部错误，请重试")

    return _sse_response(event_stream())


@router.get("/cache-stats")
async def cache_stats(_user: User = _AUTH) -> dict[str, Any]:
    """获取语义缓存统计信息。需登录。

    Returns:
        dict: 缓存命中率、条目数等统计。
    """
    return cache.stats()
