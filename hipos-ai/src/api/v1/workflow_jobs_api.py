"""远程任务上下文 API —— 方案二（Webhook 回调 + 后续工作流）的任务登记入口。

POST /api/v1/workflow-jobs      → 登记 job_id → 后续工作流 + 业务上下文
GET  /api/v1/workflow-jobs/{id} → 查询任务状态/回调次数

远程系统完成调度任务后回调 /api/v1/webhook-trigger/{path}，webhook-trigger 会按
job_id 取回本表 context 并合并进回调 body，再执行后续工作流。
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import require_permission
from src.crud.workflow_job_context_repository import WorkflowJobContextRepository
from src.crud.workflow_repository import WorkflowRepository
from src.infra.database import get_db
from src.models.user import User
from src.models.workflow import Workflow
from src.schemas.workflow_job import WorkflowJobCreate
from src.services.workflow_trigger_service import get_flow_trigger

router = APIRouter(prefix="/workflow-jobs", tags=["workflow-jobs"])


def _callback_path(wf: Workflow | None) -> str | None:
    """从后续工作流的开始节点提取 Webhook 回调路径。"""
    if wf is None:
        return None
    trigger = get_flow_trigger(wf.flow_definition)
    if not isinstance(trigger, dict) or trigger.get("type") != "webhook":
        return None
    path = str(trigger.get("path") or "").strip()
    return path or None


@router.post("", status_code=201)
async def create_workflow_job(
    data: WorkflowJobCreate,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("workflow", "write")),
) -> dict[str, Any]:
    """[POST /api/v1/workflow-jobs] 登记远程任务上下文（job_id 幂等）。"""
    wf = await WorkflowRepository(db).get_by_id(data.workflow_id)
    if wf is None:
        raise HTTPException(status_code=404, detail="后续工作流不存在")
    if not wf.is_active:
        raise HTTPException(status_code=400, detail="后续工作流已禁用")
    callback_path = _callback_path(wf)
    if callback_path is None:
        raise HTTPException(status_code=400, detail="后续工作流未配置 Webhook 触发")

    repo = WorkflowJobContextRepository(db)
    existing = await repo.get_by_job_id(data.job_id)
    if existing is not None:
        if existing.workflow_id != data.workflow_id:
            raise HTTPException(status_code=409, detail="job_id 已绑定其他后续工作流")
        return {
            **repo.to_dict(existing),
            "callback_path": callback_path,
            "created": False,
        }

    job, created = await repo.create_or_get(
        {
            "job_id": data.job_id,
            "workflow_id": data.workflow_id,
            "parent_execution_id": data.parent_execution_id,
            "context": data.context,
            "status": "pending",
        }
    )
    if not created and job.workflow_id != data.workflow_id:
        raise HTTPException(status_code=409, detail="job_id 已绑定其他后续工作流")
    await db.commit()
    return {
        **repo.to_dict(job),
        "callback_path": callback_path,
        "created": created,
    }


@router.get("/{job_id}")
async def get_workflow_job(
    job_id: str,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("workflow", "read")),
) -> dict[str, Any]:
    """[GET /api/v1/workflow-jobs/{job_id}] 查询任务状态与回调计数。"""
    repo = WorkflowJobContextRepository(db)
    job = await repo.get_by_job_id(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="远程任务不存在")
    wf = await WorkflowRepository(db).get_by_id(job.workflow_id)
    return {**repo.to_dict(job), "callback_path": _callback_path(wf)}
