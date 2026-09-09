"""ConnectorActionGrantRepository —— 连接器流程动作授权数据访问层。

exec_connector 授权闸（放行判定）与接入层（grant 管理端点）两处消费 → 抽 crud。
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.connector import ConnectorActionGrant
from src.models.workflow import Workflow


class ConnectorActionGrantRepository:
    """流程动作授权表数据访问层。"""

    def __init__(self, db: AsyncSession) -> None:
        """注入数据库会话。"""
        self.db = db

    async def get(
        self,
        workflow_id: uuid.UUID,
        connector_id: uuid.UUID,
        action_code: str,
    ) -> ConnectorActionGrant | None:
        """按 (workflow, connector, action_code) 查授权行，不存在返回 None。"""
        r = await self.db.execute(
            select(ConnectorActionGrant).where(
                ConnectorActionGrant.workflow_id == workflow_id,
                ConnectorActionGrant.connector_id == connector_id,
                ConnectorActionGrant.action_code == action_code,
            )
        )
        return r.scalar_one_or_none()

    async def get_by_id(self, grant_id: uuid.UUID) -> ConnectorActionGrant | None:
        """按 ID 查授权行，不存在返回 None。"""
        r = await self.db.execute(
            select(ConnectorActionGrant).where(ConnectorActionGrant.id == grant_id)
        )
        return r.scalar_one_or_none()

    async def upsert(
        self,
        workflow_id: uuid.UUID,
        connector_id: uuid.UUID,
        action_code: str,
        max_danger: str,
    ) -> ConnectorActionGrant:
        """幂等建/更新：同 (workflow, connector, action_code) 已存在则刷新 max_danger。"""
        row = await self.get(workflow_id, connector_id, action_code)
        if row is None:
            row = ConnectorActionGrant(
                workflow_id=workflow_id,
                connector_id=connector_id,
                action_code=action_code,
                max_danger=max_danger,
            )
            self.db.add(row)
        else:
            row.max_danger = max_danger
        await self.db.flush()
        return row

    async def list_by_action(
        self, connector_id: uuid.UUID, action_code: str
    ) -> list[tuple[ConnectorActionGrant, str]]:
        """某动作的全部流程授权（join 流程名，供动作管理弹窗展示，建时倒序）。"""
        rows = await self.db.execute(
            select(ConnectorActionGrant, Workflow.name)
            .join(Workflow, Workflow.id == ConnectorActionGrant.workflow_id)
            .where(
                ConnectorActionGrant.connector_id == connector_id,
                ConnectorActionGrant.action_code == action_code,
            )
            .order_by(ConnectorActionGrant.created_at.desc())
        )
        return [(grant, name) for grant, name in rows.all()]

    async def delete(self, grant_id: uuid.UUID) -> bool:
        """按 ID 物理删除授权行，不存在返回 False。"""
        row = await self.get_by_id(grant_id)
        if not row:
            return False
        await self.db.delete(row)
        await self.db.flush()
        return True

    @staticmethod
    def to_dict(grant: ConnectorActionGrant, workflow_name: str | None = None) -> dict[str, Any]:
        """序列化授权行（含可选流程名，供对账/动作管理展示）。"""
        return {
            "id": str(grant.id),
            "workflow_id": str(grant.workflow_id),
            "connector_id": str(grant.connector_id),
            "action_code": grant.action_code or "",
            "max_danger": grant.max_danger or "write",
            "workflow_name": workflow_name or "",
            "created_at": (grant.created_at.isoformat() if grant.created_at else ""),
        }
