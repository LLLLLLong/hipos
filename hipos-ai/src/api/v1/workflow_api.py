"""工作流 API —— 流程 CRUD + 流程执行。

GET    /api/v1/workflows        → 流程列表（分页）
GET    /api/v1/workflows/stats  → 流程统计
POST   /api/v1/workflows        → 创建流程
GET    /api/v1/workflows/{id}   → 流程详情
PUT    /api/v1/workflows/{id}   → 更新流程
DELETE /api/v1/workflows/{id}   → 删除流程
POST   /api/v1/workflows/{id}/run → 执行流程
GET    /api/v1/workflows/{id}/executions → 执行历史（分页）
POST   /api/v1/workflows/executions/{execution_id}/resume → 人工断点续跑（awaiting 审批）
"""

import asyncio
import json
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.workflow_executor import execute_workflow
from src.api.deps import get_current_user, require_permission
from src.core.guardrails import scan_injection
from src.core.pagination import paginate
from src.core.redact import redact_steps
from src.crud.workflow_execution_repository import WorkflowExecutionRepository
from src.crud.workflow_repository import WorkflowRepository
from src.infra.database import get_db
from src.models.user import User
from src.schemas.workflow import (
    CreateWorkflowRequest,
    ResumeWorkflowRequest,
    RunWorkflowRequest,
    UpdateWorkflowRequest,
    _flow_definition_error,
)
from src.services.workflow_runtime_service import (
    WorkflowResumeError,
    record_execution,
    resume_execution,
)

router = APIRouter(prefix="/workflows", tags=["workflows"])
_AUTH = Depends(get_current_user)
logger = logging.getLogger(__name__)

# 运行保护：全局并发上限 + 单次执行总时限（超时中止）
_MAX_CONCURRENT_RUNS = 4
_RUN_TOTAL_TIMEOUT = 300
_run_semaphore = asyncio.Semaphore(_MAX_CONCURRENT_RUNS)


@router.get("")
async def list_workflows(
    q: str = Query("", max_length=100),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """[GET /api/v1/workflows] 流程列表（分页；q 非空时按名称/编号/描述模糊搜索）。

    Returns:
        dict: {items, total, page, page_size} 分页结构。
    """
    repo = WorkflowRepository(db)
    items, total = await repo.list_all(keyword=q, page=page, page_size=page_size)
    return paginate([WorkflowRepository.to_dict(w) for w in items], total, page, page_size)


def _default_flow_definition() -> dict[str, Any]:
    """新建流程的默认画布：开始节点 + 结束节点。"""
    return {
        "nodes": [
            {
                "id": "start",
                "type": "start",
                "position": {"x": 80, "y": 120},
                "sourcePosition": "right",
                "targetPosition": "left",
                "data": {
                    "label": "开始",
                    "nodeType": "start",
                    "icon": "▶",
                    "inputs": [],
                    "trigger": {"type": "manual"},
                },
            },
            {
                "id": "end",
                "type": "end",
                "position": {"x": 480, "y": 120},
                "sourcePosition": "right",
                "targetPosition": "left",
                "data": {"label": "结束", "nodeType": "end", "icon": "■", "output_key": ""},
            },
        ],
        "edges": [],
    }


@router.post("", status_code=201)
async def create_workflow(
    data: CreateWorkflowRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("workflow", "write")),
) -> dict[str, Any]:
    """[POST /api/v1/workflows] 创建流程；未提供 flow_definition 时填充默认画布。

    Returns:
        dict: 新建流程（含完整 flow_definition）。
    """
    payload = data.model_dump()
    if not payload.get("flow_definition"):
        payload["flow_definition"] = _default_flow_definition()
    return WorkflowRepository.to_dict(await WorkflowRepository(db).create(payload))


@router.get("/stats", name="workflow_stats")
async def workflow_stats(db: AsyncSession = Depends(get_db), _user: User = _AUTH) -> dict[str, Any]:
    """[GET /api/v1/workflows/stats] 流程统计概览。"""
    from sqlalchemy import func, select

    from src.models.workflow import Workflow

    total = (await db.execute(select(func.count(Workflow.id)))).scalar() or 0
    draft = (
        await db.execute(
            select(func.count(Workflow.id)).where(
                Workflow.is_active.is_(True), Workflow.status == "draft"
            )
        )
    ).scalar() or 0
    active = (
        await db.execute(
            select(func.count(Workflow.id)).where(
                Workflow.is_active.is_(True), Workflow.status == "active"
            )
        )
    ).scalar() or 0
    disabled = (
        await db.execute(select(func.count(Workflow.id)).where(Workflow.is_active.is_(False)))
    ).scalar() or 0
    return {"total": total, "draft": draft, "active": active, "disabled": disabled}


@router.get("/{wf_id}/executions")
async def list_workflow_executions(
    wf_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """[GET /api/v1/workflows/{id}/executions] 流程执行历史（分页）。

    Returns:
        dict: {items, total, page, page_size} 分页结构。
    """
    items, total = await WorkflowExecutionRepository(db).list_by_workflow(wf_id, page, page_size)
    return paginate([WorkflowExecutionRepository.to_dict(e) for e in items], total, page, page_size)


@router.get("/{wf_id}")
async def get_workflow(
    wf_id: uuid.UUID, db: AsyncSession = Depends(get_db), _user: User = _AUTH
) -> dict[str, Any]:
    """[GET /api/v1/workflows/{id}] 流程详情（返回完整定义，不做脱敏）。

    详情返回完整 flow_definition 供编辑器加载画布，避免保存时被标记覆盖。

    Raises:
        HTTPException: 404 流程不存在。
    """
    wf = await WorkflowRepository(db).get_by_id(wf_id)
    if not wf:
        raise HTTPException(status_code=404, detail="流程不存在")
    # 详情返回完整定义：编辑器加载画布需完整提示词/源码，脱敏会导致保存时被标记覆盖
    return WorkflowRepository.to_dict(wf, redact=False)


@router.put("/{wf_id}")
async def update_workflow(
    wf_id: uuid.UUID,
    data: UpdateWorkflowRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("workflow", "write")),
) -> dict[str, Any]:
    """[PUT /api/v1/workflows/{id}] 更新流程（仅更新传入的字段）。

    Raises:
        HTTPException: 404 流程不存在。
    """
    wf = await WorkflowRepository(db).update(wf_id, data.model_dump(exclude_none=True))
    if not wf:
        raise HTTPException(status_code=404, detail="流程不存在")
    return WorkflowRepository.to_dict(wf)


@router.delete("/{wf_id}", status_code=204)
async def delete_workflow(
    wf_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("workflow", "write")),
) -> None:
    """[DELETE /api/v1/workflows/{id}] 删除流程（软删除），成功返回 204。

    Raises:
        HTTPException: 404 流程不存在。
    """
    if not await WorkflowRepository(db).delete(wf_id):
        raise HTTPException(status_code=404, detail="流程不存在")


@router.post("/{wf_id}/run")
async def run_workflow(
    wf_id: uuid.UUID,
    data: RunWorkflowRequest | None = None,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("workflow", "run")),
) -> dict[str, Any]:
    """[POST /api/v1/workflows/{id}/run] 执行流程。

    执行语义：
    - 入参先经提示词注入扫描（guardrails）通过后才进入 LLM；
    - 防重入：全局并发上限 4（信号量），满时返回 429 请稍后重试；
    - 单次执行总时限 300s，超时中止并返回 error 字段；
    - 执行结果与 steps 落库（source_type=manual），响应剥离渲染后提示词。

    Args:
        wf_id: 流程 UUID。
        data: 入参 {inputs: {...}}，键对应开始节点的输入变量。
        db: 数据库会话。
        _user: 当前执行用户。

    Returns:
        dict: {"workflow_id": str, "output": ..., "steps": [...], "error": ...}

    Raises:
        HTTPException: 404 流程不存在；400 已禁用/定义为空/定义超限/入参含注入模式；
            429 并发已达上限。
    """
    wf = await WorkflowRepository(db).get_by_id(wf_id)
    if not wf:
        raise HTTPException(status_code=404, detail="流程不存在")
    if not wf.is_active:
        raise HTTPException(status_code=400, detail="工作流已禁用")
    if not wf.flow_definition:
        raise HTTPException(status_code=400, detail="流程定义为空")
    limit_error = _flow_definition_error(wf.flow_definition)
    if limit_error:
        raise HTTPException(status_code=400, detail=limit_error)

    inputs = data.inputs if data else {}

    # 护栏：运行入参直通 LLM 前扫描提示词注入模式
    for key, value in inputs.items():
        if isinstance(value, str) and not scan_injection(value).passed:
            logger.warning("工作流运行入参被拦截: input=%s", key)
            raise HTTPException(status_code=400, detail="输入包含不安全内容，已拦截")

    # 并发上限（信号量满 → 429）+ 单次执行总时限（超时中止）
    # asyncio.Semaphore 无 acquire_nowait；locked() 检查与 acquire() 之间无 await，
    # 事件循环不切换即无竞态，语义等价于「不等待直接获取，满则 429」
    if _run_semaphore.locked():
        raise HTTPException(status_code=429, detail="并发执行已达上限，请稍后重试")
    await _run_semaphore.acquire()
    start = time.time()
    # run 前预生成 execution id——节点网关出口按该 id 记 token_usage，
    # 完成后聚合 cost/tokens 回写执行记录（usage 行在网关独立会话已先行提交）
    execution_id = uuid.uuid4()
    try:
        try:
            result = await asyncio.wait_for(
                execute_workflow(
                    wf.flow_definition,
                    inputs=inputs,
                    usage_ctx={
                        "endpoint": f"/workflow/run/{wf_id}",
                        "user_id": _user.id,
                        # 运行时审批：manual 值守源——流程动作无授权时挂起待审而非立即拒绝
                        "hitl": True,
                    },
                    workflow_execution_id=execution_id,
                    workflow_id=wf_id,  # 流程归属：connector 授权闸按此查 grant
                ),
                timeout=_RUN_TOTAL_TIMEOUT,
            )
        except asyncio.TimeoutError:
            result = {"output": "", "steps": [], "error": "工作流执行超时，已中止"}
    finally:
        _run_semaphore.release()
    duration_ms = int((time.time() - start) * 1000)

    # output 可能非 str（code/JSON 节点返回 dict/list），Text 列需转 JSON 字符串
    output = result.get("output", "")
    if output is not None and not isinstance(output, str):
        output = json.dumps(output, ensure_ascii=False)

    # awaiting：遇断点落 awaiting 态 + resume_state/pending_info（供执行历史续跑）
    awaiting = result.get("status") == "awaiting"
    await record_execution(
        workflow_id=wf_id,
        user_id=_user.id,
        source_type="manual",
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

    # 响应剥离执行步骤中的渲染后提示词；checkpoint 现场仅落库续跑用，不回传
    public = {k: v for k, v in result.items() if k != "checkpoint"}
    # execution_id 随响应返回（awaiting 时前端可直接对该执行发起审批续跑；
    # resume 端点按归属/管理员鉴权，UUID 不可枚举，不构成越权面）
    return {"workflow_id": str(wf_id), "execution_id": str(execution_id), **redact_steps(public)}


@router.post("/executions/{execution_id}/resume")
async def resume_workflow_execution(
    execution_id: uuid.UUID,
    data: ResumeWorkflowRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """[POST /api/v1/workflows/executions/{id}/resume] 人工断点续跑（awaiting 审批/输入）。

    对 status=awaiting 的执行注入人工值（approve）或中止（reject），就地回写同一
    execution 终态/续挂态后返回续跑结果（含完整 steps）。校验失败语义：
    404 不存在 / 403 无归属 / 409 非 awaiting 态 / 429 并发上限。

    Args:
        execution_id: 待续跑的执行记录 id。
        data: {decision: approve|reject, inputs?: {ref: 值}}。
        db: 数据库会话。
        _user: 当前登录用户（执行归属人或 admin 才能续跑）。

    Returns:
        dict: {"execution_id", "output", "steps", ...}；终态含 error 或 status=awaiting
        （续跑再遇断点）与 awaiting_node。
    """
    # 并发上限（与运行同信号量）：满时 429 请稍后重试
    if _run_semaphore.locked():
        raise HTTPException(status_code=429, detail="并发执行已达上限，请稍后重试")
    await _run_semaphore.acquire()
    try:
        try:
            result = await resume_execution(
                execution_id=execution_id, user=_user, decision=data.decision, inputs=data.inputs
            )
        except WorkflowResumeError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    finally:
        _run_semaphore.release()
    return {"execution_id": str(execution_id), **result}
