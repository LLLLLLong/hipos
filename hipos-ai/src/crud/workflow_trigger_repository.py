"""WorkflowTriggerRepository —— 通用状态变更触发规则数据访问层。"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.workflow_trigger import WorkflowTrigger


class WorkflowTriggerRepository:
    """状态变更触发规则数据访问层。"""

    def __init__(self, db: AsyncSession):
        """初始化仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_active_rules(
        self, trigger_type: str, source_type: str, source_status: str
    ) -> list[WorkflowTrigger]:
        """按触发类型 + 源类型 + 源状态查激活的触发规则。"""
        result = await self.db.execute(
            select(WorkflowTrigger).where(
                WorkflowTrigger.trigger_type == trigger_type,
                WorkflowTrigger.source_type == source_type,
                WorkflowTrigger.source_status == source_status,
                WorkflowTrigger.is_active.is_(True),
            )
        )
        return list(result.scalars().all())
