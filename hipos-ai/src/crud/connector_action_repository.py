"""ConnectorActionRepository —— 连接器业务动作数据访问层。

API 与 workflow 执行器两处消费 → 抽 crud 而非内联。
"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.connector import ConnectorAction


class ConnectorActionRepository:
    """连接器动作目录数据访问层。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def list_by_connector(self, connector_id: uuid.UUID) -> list[ConnectorAction]:
        """按连接器列动作（创建时间倒序）。"""
        rows = await self.db.execute(
            select(ConnectorAction)
            .where(ConnectorAction.connector_id == connector_id)
            .order_by(ConnectorAction.created_at.desc())
        )
        return list(rows.scalars().all())

    async def get_by_id(self, action_id: uuid.UUID) -> ConnectorAction | None:
        """按 ID 查动作，不存在返回 None。"""
        r = await self.db.execute(
            select(ConnectorAction).where(ConnectorAction.id == action_id)
        )
        return r.scalar_one_or_none()

    async def get_by_code(self, code: str) -> ConnectorAction | None:
        """按语义 code 查动作（全局唯一），不存在返回 None。"""
        r = await self.db.execute(
            select(ConnectorAction).where(ConnectorAction.code == code)
        )
        return r.scalar_one_or_none()

    async def create(self, connector_id: uuid.UUID, data: dict[str, Any]) -> ConnectorAction:
        """创建动作并 flush（code 由调用方保证唯一，DB 唯一约束兜底）。"""
        action = ConnectorAction(connector_id=connector_id, **data)
        self.db.add(action)
        await self.db.flush()
        return action

    async def update(
        self, action_id: uuid.UUID, data: dict[str, Any]
    ) -> ConnectorAction | None:
        """按 ID 更新动作非空字段并 flush，不存在返回 None。"""
        action = await self.get_by_id(action_id)
        if not action:
            return None
        for key, value in data.items():
            if value is not None:
                setattr(action, key, value)
        await self.db.flush()
        return action

    async def delete(self, action_id: uuid.UUID) -> bool:
        """按 ID 物理删除动作（存量 ConnectorCall.action_id 由 FK SET NULL），成功返回 True。"""
        action = await self.get_by_id(action_id)
        if not action:
            return False
        await self.db.delete(action)
        await self.db.flush()
        return True

    @staticmethod
    def to_dict(action: ConnectorAction) -> dict[str, Any]:
        """序列化动作响应（含 danger/idempotent/params_schema 完整契约字段）。"""
        return {
            "id": str(action.id),
            "connector_id": str(action.connector_id),
            "code": action.code or "",
            "name": action.name,
            "description": action.description or "",
            "method": (action.method or "POST").upper(),
            "path": action.path or "",
            "params_schema": action.params_schema if action.params_schema is not None else [],
            "danger": action.danger or "read",
            "idempotent": bool(action.idempotent),
            "output_fields": action.output_fields,
            "is_active": bool(action.is_active),
            "created_at": action.created_at.isoformat() if action.created_at else "",
        }
