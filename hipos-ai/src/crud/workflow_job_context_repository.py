"""WorkflowJobContextRepository —— 远程任务上下文数据访问层。"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.workflow_job_context import WorkflowJobContext


class WorkflowJobContextRepository:
    """远程任务上下文仓储。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def get_by_job_id(self, job_id: str) -> WorkflowJobContext | None:
        """按业务 job_id 查询任务上下文。"""
        return (
            await self.db.execute(
                select(WorkflowJobContext).where(WorkflowJobContext.job_id == job_id)
            )
        ).scalar_one_or_none()

    async def create_or_get(self, data: dict[str, Any]) -> tuple[WorkflowJobContext, bool]:
        """幂等登记：job_id 已存在返回既有行，否则创建。返回 (行, 是否新建)。"""
        existing = await self.get_by_job_id(str(data["job_id"]))
        if existing is not None:
            return existing, False
        job = WorkflowJobContext(**data)
        self.db.add(job)
        try:
            await self.db.flush()
            return job, True
        except IntegrityError:
            # 并发同 job_id：唯一索引判负，回读胜者
            await self.db.rollback()
            existing = await self.get_by_job_id(str(data["job_id"]))
            if existing is None:
                raise
            return existing, False

    async def mark_callback(self, job: WorkflowJobContext, status: str) -> None:
        """回写回调结果状态并累计回调次数。"""
        job.status = status
        job.callback_count = int(job.callback_count or 0) + 1
        job.last_callback_at = datetime.now()
        await self.db.flush()

    @staticmethod
    def to_dict(job: WorkflowJobContext) -> dict[str, Any]:
        """序列化为 API 响应。"""
        return {
            "id": str(job.id),
            "job_id": job.job_id,
            "workflow_id": str(job.workflow_id),
            "parent_execution_id": (
                str(job.parent_execution_id) if job.parent_execution_id else None
            ),
            "context": job.context if job.context is not None else {},
            "status": job.status or "pending",
            "callback_count": job.callback_count or 0,
            "last_callback_at": job.last_callback_at.isoformat() if job.last_callback_at else None,
            "created_at": job.created_at.isoformat() if job.created_at else None,
            "updated_at": job.updated_at.isoformat() if job.updated_at else None,
        }
