"""工作流统一执行记录服务 —— 手动/Webhook/状态触发/定时链路共用：执行 + 落库 + 审计。

awaiting 人工断点：record_execution 承接 status=awaiting + resume_state/pending_info；
resume_execution 负责对已挂起执行注入人工值续跑并就地回写同一 execution 终态/续挂态。
"""

import asyncio
import json
import logging
import time
import uuid
from datetime import datetime
from typing import Any

from src.agent.workflow_executor import execute_workflow
from src.core.audit import log_audit
from src.core.token_tracker import get_workflow_execution_usage
from src.crud.connector_grant_repository import ConnectorActionGrantRepository
from src.crud.connector_repository import ConnectorCallRepository
from src.crud.workflow_callback_repository import WorkflowCallbackRepository
from src.crud.workflow_execution_repository import WorkflowExecutionRepository
from src.crud.workflow_repository import WorkflowRepository
from src.infra.database import AsyncSessionLocal
from src.models.workflow import Workflow

logger = logging.getLogger(__name__)

# resume 单段总时限：断点后续执行同 manual 口径，超时按 error 终态回写
_RESUME_TOTAL_TIMEOUT = 300
# 同 execution 的并发 resume 用进程内锁串行（防双批续跑重复外呼）；键长期保留量小可接受
_resume_locks: dict[str, asyncio.Lock] = {}


class WorkflowResumeError(Exception):
    """resume 校验失败：携带 HTTP 语义，供 API 层映射 404/403/409。"""

    def __init__(self, status_code: int, detail: str) -> None:
        """状态码 + 固定对外文案。"""
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def record_execution(
    *,
    workflow_id: Any,
    user_id: Any,
    source_type: str,
    status: str,
    inputs: dict[str, Any],
    output: Any,
    steps: Any,
    duration_ms: int,
    error: Any,
    execution_id: uuid.UUID | None = None,
    resume_state: dict[str, Any] | None = None,
    pending_info: dict[str, Any] | None = None,
) -> None:
    """落执行记录 + 审计日志。独立会话，任一失败只记日志不阻断主流程。

    execution_id 非空（run 前预生成的归属 id）时，按该 id 聚合 token_usage
    （执行内成功 LLM 调用）写回 cost/total_tokens 列，供执行历史成本读侧免 join。
    status=awaiting 时携带 resume_state（续跑 checkpoint）与 pending_info
    （挂起元数据），供 POST /workflow/executions/{id}/resume 续跑。
    """
    try:
        async with AsyncSessionLocal() as db:
            data: dict[str, Any] = {
                "workflow_id": workflow_id,
                "user_id": user_id,
                "status": status,
                "inputs": inputs,
                "output": output,
                "steps": steps,
                "duration_ms": duration_ms,
                "error": error,
            }
            # awaiting：断点现场只随挂起态落列（终态行保持空）
            if status == "awaiting":
                data["resume_state"] = resume_state
                data["pending_info"] = pending_info
            # run 前预生成 id 需显式透传（与 execute_workflow 归属同一 execution）；
            # None（缺省路径）省略以触发 ORM PK 默认值
            if execution_id is not None:
                data["id"] = execution_id
            exe = await WorkflowExecutionRepository(db).create(data)
            if execution_id is not None:
                usage = await get_workflow_execution_usage(db, execution_id)
                exe.total_tokens = int(usage["total_tokens"])
                exe.cost_estimate = float(usage["cost"])
            await db.commit()
    except Exception:
        logger.exception("工作流执行日志落库失败 workflow_id=%s", workflow_id)
    try:
        async with AsyncSessionLocal() as db:
            await log_audit(
                db,
                user_id=user_id,
                action="workflow_run",
                resource="workflow",
                resource_id=str(workflow_id),
                detail=f"[{source_type}] 执行流程",
                # awaiting 挂起不算失败，审计记 pending（与 connector call 语义一致）
                status=(
                    "success"
                    if status == "success"
                    else "pending" if status == "awaiting" else "failed"
                ),
            )
            await db.commit()
    except Exception:
        logger.exception("工作流执行审计落库失败 workflow_id=%s", workflow_id)


async def run_and_record(
    workflow: Workflow,
    inputs: dict[str, Any],
    user_id: Any = None,
    source_type: str = "manual",
) -> dict[str, Any]:
    """执行流程并统一记录执行 + 审计。异常记录为失败执行并返回错误结果，不抛出。

    run 前预生成 execution_id 透传 execute_workflow（节点网关按次记 usage），
    完成后按 id 聚合 cost/tokens 回写 execution（user_id 为 None 的定时触发不归属用户）。
    """
    execution_id = uuid.uuid4()
    usage_endpoint = f"/workflow/run/{workflow.id}"
    start = time.monotonic()
    try:
        result = await execute_workflow(
            workflow.flow_definition,
            inputs=inputs,
            usage_ctx={"endpoint": usage_endpoint, "user_id": user_id},
            workflow_execution_id=execution_id,
            workflow_id=workflow.id,  # 流程归属：connector 授权闸按此查 grant
        )
    except Exception:
        logger.exception("工作流执行异常: %s (%s)", workflow.name, workflow.id)
        result = {"output": "", "steps": [], "error": "工作流执行失败"}
    duration_ms = int((time.monotonic() - start) * 1000)
    output = result.get("output", "")
    if output is not None and not isinstance(output, str):
        output = json.dumps(output, ensure_ascii=False)
    # awaiting：遇断点落 awaiting 态 + resume_state/pending_info，供执行历史续跑
    awaiting = result.get("status") == "awaiting"
    await record_execution(
        workflow_id=workflow.id,
        user_id=user_id,
        source_type=source_type,
        status="awaiting" if awaiting else ("error" if result.get("error") else "success"),
        inputs=inputs,
        output=output,
        steps=result.get("steps", []),
        duration_ms=duration_ms,
        error=result.get("error"),
        execution_id=execution_id,
        resume_state=result.get("checkpoint") if awaiting else None,
        pending_info=result.get("awaiting_node") if awaiting else None,
    )
    return _without_checkpoint(result)


def _without_checkpoint(result: dict[str, Any]) -> dict[str, Any]:
    """剥离响应中的 checkpoint 现场（含 context 快照）：仅落库供续跑，不回传调用方。"""
    if isinstance(result, dict) and "checkpoint" in result:
        public = dict(result)
        public.pop("checkpoint", None)
        return public
    return result


def _is_admin(user: Any) -> bool:
    """操作者是否拥有 admin 角色（resume 归属放行复用）。"""
    return any(str(getattr(r, "name", "")).lower() == "admin" for r in (user.roles or []))


async def resume_execution(
    *,
    execution_id: uuid.UUID,
    user: Any,
    decision: str,
    inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """续跑一条 awaiting 挂起的执行：校验 → 带种子执行下游 → 就地回写同一 execution。

    decision=approve 把 inputs 注入 context 并激活断点出边续跑；reject 中止流程记 error
    终态。续跑自身再遇断点 → 行状态回 awaiting（换新 checkpoint）。全程进程内按
    execution 串行锁防双批续跑（同 key 并发时后到者排队）。

    Raises:
        WorkflowResumeError: 404 不存在 / 403 无归属 / 409 非 awaiting 态。
    """
    lock = _resume_locks.setdefault(str(execution_id), asyncio.Lock())
    async with lock:
        # 独立会话读取执行/流程行 + 校验；定义与现场取回后释放会话再执行
        async with AsyncSessionLocal() as db:
            exe = await WorkflowExecutionRepository(db).get_by_id(execution_id)
            if exe is None:
                raise WorkflowResumeError(404, "执行记录不存在")
            wf = await WorkflowRepository(db).get_by_id(exe.workflow_id)
            if wf is None:
                raise WorkflowResumeError(404, "关联流程不存在")
            if not _is_admin(user):
                if exe.user_id is None:
                    raise WorkflowResumeError(403, "该执行由系统触发，仅管理员可审批")
                if exe.user_id != user.id:
                    raise WorkflowResumeError(403, "无权操作该执行")
            if exe.status != "awaiting" or not exe.resume_state:
                raise WorkflowResumeError(409, "该执行不处于待人工审批状态")
            if not wf.flow_definition:
                raise WorkflowResumeError(400, "流程定义为空")
            seed = dict(exe.resume_state)
            seed["decision"] = decision
            seed["inputs"] = inputs or {}
            wf_def = wf.flow_definition
            wf_id = wf.id
            # 运行时审批：连接器动作授权待审先按决策结算（approve 补授权 grant /
            # reject 落 denied），再带种子续跑放行/中止；画布 awaiting 断点无结算直达续跑
            pending_info = dict(exe.pending_info or {})
            if pending_info.get("kind") == "callback":
                raise WorkflowResumeError(
                    409, "该执行正在等待远程回调，请通过回调接口恢复"
                )
            connector_pending = (
                dict(pending_info) if pending_info.get("kind") == "connector_action" else None
            )
        if connector_pending is not None:
            await _settle_connector_pending(
                decision=decision,
                pending=connector_pending,
                workflow_id=wf_id,
                user_id=user.id,
            )
        usage_endpoint = f"/workflow/run/{wf_id}"
        start = time.monotonic()
        try:
            result = await asyncio.wait_for(
                execute_workflow(
                    wf_def,
                    inputs=None,
                    usage_ctx={"endpoint": usage_endpoint, "user_id": user.id},
                    workflow_execution_id=execution_id,
                    workflow_id=wf_id,  # 流程归属：connector 授权闸按此查 grant
                    seed=seed,
                ),
                timeout=_RESUME_TOTAL_TIMEOUT,
            )
        except asyncio.TimeoutError:
            logger.warning("工作流续跑超时中止: execution=%s", execution_id)
            result = {"output": "", "steps": [], "error": "人工审批后续执行超时，已中止"}
        except Exception:
            logger.exception("工作流续跑异常: execution=%s", execution_id)
            result = {"output": "", "steps": [], "error": "工作流执行失败"}
        duration_ms = int((time.monotonic() - start) * 1000)
        await _write_resume_result(
            execution_id=execution_id, result=result, duration_delta=duration_ms
        )
        return _without_checkpoint(result)


async def _write_resume_result(
    *,
    execution_id: uuid.UUID,
    result: dict[str, Any],
    duration_delta: int,
) -> None:
    """就地回写续跑结果到同一 execution（awaiting 续挂 / 终态 success|error）。"""
    try:
        output = result.get("output", "")
        if output is not None and not isinstance(output, str):
            output = json.dumps(output, ensure_ascii=False)
        is_awaiting = result.get("status") == "awaiting"
        async with AsyncSessionLocal() as db:
            repo = WorkflowExecutionRepository(db)
            exe = await repo.get_by_id(execution_id)
            if exe is None:
                return
            exe.duration_ms = int((exe.duration_ms or 0) + duration_delta)
            if is_awaiting:
                exe.status = "awaiting"
                exe.resume_state = result.get("checkpoint")
                exe.pending_info = result.get("awaiting_node")
                exe.output = output
                exe.steps = result.get("steps", [])
                exe.error = None
            else:
                exe.status = "error" if result.get("error") else "success"
                exe.steps = result.get("steps", [])
                exe.output = output
                exe.error = result.get("error")
                # 终态清空断点现场（同一执行行内续跑完成，历史不分裂）
                exe.resume_state = None
                exe.pending_info = None
            # 成本聚合按原 execution id 绝对写回（重复回写不翻倍）
            usage = await get_workflow_execution_usage(db, execution_id)
            exe.total_tokens = int(usage["total_tokens"])
            exe.cost_estimate = float(usage["cost"])
            await db.commit()
    except Exception:
        logger.exception("工作流续跑结果回写失败 execution_id=%s", execution_id)


async def _settle_connector_pending(
    *,
    decision: str,
    pending: dict[str, Any],
    workflow_id: Any,
    user_id: Any,
) -> None:
    """运行时审批结算：连接器动作授权待审——approve 先 upsert 流程动作授权 grant（续跑
    重跑该节点时闸查到新授权放行真实外呼）；reject 落 denied 调用记录 + 审计（续跑中止）。
    独立会话，落库失败只记日志不阻断审批决策。"""
    connector_uuid = uuid.UUID(str(pending.get("connector_id") or ""))
    action_code = str(pending.get("action_code") or "")
    danger = str(pending.get("danger") or "write")
    key = f"{connector_uuid}:{action_code}"
    raw_action_id = str(pending.get("action_id") or "")
    action_id = uuid.UUID(raw_action_id) if raw_action_id else None
    try:
        async with AsyncSessionLocal() as db:
            if decision == "approve":
                await ConnectorActionGrantRepository(db).upsert(
                    workflow_id=workflow_id,
                    connector_id=connector_uuid,
                    action_code=action_code,
                    max_danger=danger,
                )
                audit_action = "connector_action_approved"
                status = "approved"
            else:
                await ConnectorCallRepository(db).create(
                    {
                        "connector_id": connector_uuid,
                        "workflow_id": workflow_id,
                        "action_id": action_id,
                        "action_code": action_code,
                        "idempotency_key": pending.get("idempotency_key") or None,
                        "status": "denied",
                        "request_payload": pending.get("request_body") or {},
                        "error": "人工审批已拒绝，流程中止",
                    }
                )
                audit_action = "connector_action_denied"
                status = "denied"
            await log_audit(
                db,
                user_id=user_id,
                action=audit_action,
                resource="connector_call",
                resource_id=key,
                detail=f"workflow={workflow_id} {key} danger={danger} 人工{status}",
                status=status,
            )
            await db.commit()
    except Exception:
        logger.exception("连接器动作审批结算落库失败 %s", key)


async def _fail_awaiting_execution(execution_id: uuid.UUID, error: str) -> None:
    """把仍处于 awaiting 的执行标记为失败并清理断点现场。"""
    try:
        async with AsyncSessionLocal() as db:
            exe = await WorkflowExecutionRepository(db).get_by_id(execution_id)
            if exe is None or exe.status != "awaiting":
                return
            exe.status = "error"
            exe.error = error
            exe.resume_state = None
            exe.pending_info = None
            await db.commit()
    except Exception:
        logger.exception("回调失败/超时回写执行状态失败 execution_id=%s", execution_id)


async def resume_callback_execution(
    callback_id: uuid.UUID,
    payload: Any,
    result_status: str,
) -> dict[str, Any]:
    """系统恢复：回调 token 已校验，用 payload 恢复原 execution。

    callback 行状态机 received → resuming → resumed/failed，DB 抢占防多 worker
    重复恢复；execution 尚未就绪时退回 received，由 callback_dispatch_loop 重试。
    """
    async with AsyncSessionLocal() as db:
        repo = WorkflowCallbackRepository(db)
        cb = await repo.claim_for_resume(callback_id)
        if cb is None:
            current = await repo.get_by_id(callback_id)
            return {"status": current.status if current else "not_found"}

    async with AsyncSessionLocal() as db:
        exe = await WorkflowExecutionRepository(db).get_by_id(cb.execution_id)
        wf = await WorkflowRepository(db).get_by_id(cb.workflow_id)

    if cb.expires_at < datetime.now():
        async with AsyncSessionLocal() as db:
            await WorkflowCallbackRepository(db).set_status(
                callback_id, "timeout", completed=True
            )
        await _fail_awaiting_execution(cb.execution_id, "远程任务回调超时")
        return {"status": "timeout", "execution_id": str(cb.execution_id)}

    if (
        exe is None
        or wf is None
        or not wf.flow_definition
        or exe.status != "awaiting"
        or not exe.resume_state
    ):
        async with AsyncSessionLocal() as db:
            await WorkflowCallbackRepository(db).release_claim(callback_id)
        return {"status": "not_ready"}

    if result_status == "failed":
        await _write_resume_result(
            execution_id=cb.execution_id,
            result={"output": "", "steps": [], "error": "远程任务回调失败"},
            duration_delta=0,
        )
        async with AsyncSessionLocal() as db:
            await WorkflowCallbackRepository(db).set_status(
                callback_id, "failed", completed=True
            )
        return {"status": "failed", "execution_id": str(cb.execution_id)}

    pending = dict(exe.pending_info or {})
    ref = (cb.ref or "").strip() or str(pending.get("ref") or "callback_payload")
    seed = dict(exe.resume_state)
    seed["decision"] = "approve"
    seed["inputs"] = {ref: payload}
    start = time.monotonic()
    try:
        result = await asyncio.wait_for(
            execute_workflow(
                wf.flow_definition,
                inputs=None,
                usage_ctx={
                    "endpoint": f"/workflow/run/{wf.id}",
                    "user_id": exe.user_id,
                },
                workflow_execution_id=cb.execution_id,
                workflow_id=wf.id,
                seed=seed,
            ),
            timeout=_RESUME_TOTAL_TIMEOUT,
        )
    except asyncio.TimeoutError:
        result = {"output": "", "steps": [], "error": "回调后续执行超时，已中止"}
    except Exception:
        logger.exception("回调续跑异常: callback=%s", callback_id)
        result = {"output": "", "steps": [], "error": "工作流执行失败"}

    duration_ms = int((time.monotonic() - start) * 1000)
    await _write_resume_result(
        execution_id=cb.execution_id, result=result, duration_delta=duration_ms
    )
    final_status = "failed" if result.get("error") else "resumed"
    async with AsyncSessionLocal() as db:
        await WorkflowCallbackRepository(db).set_status(
            callback_id, final_status, completed=True
        )
    return {
        "status": final_status,
        "execution_id": str(cb.execution_id),
        "output": result.get("output", ""),
    }


async def expire_callback(callback_id: uuid.UUID) -> None:
    """到期回调：标记 timeout 并结束仍挂起的执行（回调迟到/未到共用）。"""
    async with AsyncSessionLocal() as db:
        cb = await WorkflowCallbackRepository(db).get_by_id(callback_id)
    if cb is None:
        return
    async with AsyncSessionLocal() as db:
        timed_out = await WorkflowCallbackRepository(db).mark_timeout(callback_id)
    if timed_out:
        await _fail_awaiting_execution(cb.execution_id, "远程任务回调超时")


async def callback_dispatch_loop() -> None:
    """重试已收到但尚未恢复的回调（处理回调早于 checkpoint 落库的竞态）。"""
    while True:
        try:
            async with AsyncSessionLocal() as db:
                rows = await WorkflowCallbackRepository(db).list_by_status(
                    "received", 20
                )
            for row in rows:
                try:
                    await resume_callback_execution(
                        row.id, row.payload, row.result_status or "success"
                    )
                except Exception:
                    logger.exception("回调恢复失败: callback=%s", row.id)
        except Exception:
            logger.warning("回调恢复轮询失败", exc_info=True)
        await asyncio.sleep(5)


async def callback_timeout_loop() -> None:
    """扫描到期未恢复的回调，标记 timeout 并结束挂起执行。"""
    while True:
        try:
            async with AsyncSessionLocal() as db:
                rows = await WorkflowCallbackRepository(db).list_expired(
                    datetime.now(), 50
                )
            for row in rows:
                async with AsyncSessionLocal() as db:
                    timed_out = await WorkflowCallbackRepository(db).mark_timeout(
                        row.id
                    )
                if timed_out:
                    await _fail_awaiting_execution(
                        row.execution_id, "远程任务回调超时"
                    )
        except Exception:
            logger.warning("回调超时扫描失败", exc_info=True)
        await asyncio.sleep(30)
