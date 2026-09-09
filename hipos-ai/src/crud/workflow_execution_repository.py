"""WorkflowExecutionRepository —— 工作流执行日志数据访问层。"""
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.redact import HIDDEN, redact_steps
from src.models.workflow_execution import WorkflowExecution


class WorkflowExecutionRepository:
    """工作流执行记录数据访问层（落库 + 查询；resume 就地回写由 service 改 ORM 属性提交）。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def create(self, data: dict[str, Any]) -> WorkflowExecution:
        """创建执行记录并 flush。"""
        exe = WorkflowExecution(**data)
        self.db.add(exe)
        await self.db.flush()
        return exe

    async def get_by_id(self, execution_id: uuid.UUID) -> WorkflowExecution | None:
        """按 id 查执行记录（resume 端点用）。"""
        return await self.db.get(WorkflowExecution, execution_id)

    async def list_by_workflow(
        self, workflow_id: uuid.UUID, page: int = 1, page_size: int = 20
    ) -> tuple[list[WorkflowExecution], int]:
        """分页返回某工作流的执行记录列表与总数（按创建时间倒序）。"""
        base = select(WorkflowExecution).where(WorkflowExecution.workflow_id == workflow_id)
        total = (await self.db.execute(
            select(func.count()).select_from(WorkflowExecution).where(
                WorkflowExecution.workflow_id == workflow_id
            )
        )).scalar() or 0
        items = list((await self.db.execute(
            base.order_by(WorkflowExecution.created_at.desc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all())
        return items, total

    async def last_created_at(self, workflow_id: uuid.UUID) -> datetime | None:
        """最近一次执行时间（定时触发同分钟去重用）。"""
        r = await self.db.execute(
            select(func.max(WorkflowExecution.created_at)).where(
                WorkflowExecution.workflow_id == workflow_id
            )
        )
        return r.scalar_one_or_none()

    @staticmethod
    def to_dict(exe: WorkflowExecution) -> dict[str, Any]:
        """序列化执行记录：入参/输出置标记、步骤剥离渲染后提示词，保留状态/耗时等元数据。"""
        return {
            "id": str(exe.id),
            "workflow_id": str(exe.workflow_id),
            "user_id": str(exe.user_id) if exe.user_id else None,
            "status": exe.status or "",
            "inputs": HIDDEN,
            "output": HIDDEN,
            "steps": redact_steps(exe.steps),
            "duration_ms": exe.duration_ms or 0,
            "total_tokens": exe.total_tokens or 0,
            "cost": round(exe.cost_estimate or 0.0, 6),
            "error": exe.error,
            # awaiting 态额外暴露挂起元数据供前端渲染审批弹层；resume_state 现场快照不回传
            "pending_info": exe.pending_info if exe.status == "awaiting" else None,
            "created_at": exe.created_at.isoformat() if exe.created_at else "",
        }
