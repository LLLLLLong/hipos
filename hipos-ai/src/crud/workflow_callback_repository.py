"""WorkflowCallbackRepository —— 回调节点数据访问层。"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.workflow_callback import WorkflowCallback


class WorkflowCallbackRepository:
    """远程回调记录仓储。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def create(self, data: dict[str, Any]) -> WorkflowCallback:
        """创建回调记录并 flush。"""
        callback = WorkflowCallback(**data)
        self.db.add(callback)
        await self.db.flush()
        return callback

    async def get_by_id(self, callback_id: uuid.UUID) -> WorkflowCallback | None:
        """按 ID 查询回调记录。"""
        return await self.db.get(WorkflowCallback, callback_id)

    async def mark_received(
        self, callback_id: uuid.UUID, payload: Any, result_status: str = "success"
    ) -> bool:
        """回调到达：pending/received → received，累计次数并记录 payload/结果状态。"""
        now = datetime.now()
        result = await self.db.execute(
            update(WorkflowCallback)
            .where(
                WorkflowCallback.id == callback_id,
                WorkflowCallback.status.in_(("pending", "received")),
            )
            .values(
                status="received",
                result_status=result_status,
                payload=payload,
                callback_count=WorkflowCallback.callback_count + 1,
                last_callback_at=now,
            )
            .returning(WorkflowCallback.id)
        )
        await self.db.commit()
        return result.scalar_one_or_none() is not None

    async def mark_timeout(self, callback_id: uuid.UUID) -> bool:
        """到期未恢复：pending/received → timeout（并发已被 resume 时不动）。"""
        result = await self.db.execute(
            update(WorkflowCallback)
            .where(
                WorkflowCallback.id == callback_id,
                WorkflowCallback.status.in_(("pending", "received")),
            )
            .values(status="timeout", completed_at=datetime.now())
            .returning(WorkflowCallback.id)
        )
        await self.db.commit()
        return result.scalar_one_or_none() is not None

    async def claim_for_resume(self, callback_id: uuid.UUID) -> WorkflowCallback | None:
        """抢占 resume 权：received → resuming（多 worker 只有一个成功）。"""
        result = await self.db.execute(
            update(WorkflowCallback)
            .where(
                WorkflowCallback.id == callback_id,
                WorkflowCallback.status == "received",
            )
            .values(status="resuming")
            .returning(WorkflowCallback.id)
        )
        claimed = result.scalar_one_or_none()
        await self.db.commit()
        if claimed is None:
            return None
        return await self.get_by_id(callback_id)

    async def set_status(
        self, callback_id: uuid.UUID, status: str, *, completed: bool = False
    ) -> None:
        """更新状态；completed=True 时同时写 completed_at。"""
        values: dict[str, Any] = {"status": status}
        if completed:
            values["completed_at"] = datetime.now()
        await self.db.execute(
            update(WorkflowCallback)
            .where(WorkflowCallback.id == callback_id)
            .values(**values)
        )
        await self.db.commit()

    async def release_claim(self, callback_id: uuid.UUID) -> None:
        """resume 未就绪时把 resuming 退回 received，供后台重试。"""
        await self.db.execute(
            update(WorkflowCallback)
            .where(
                WorkflowCallback.id == callback_id,
                WorkflowCallback.status == "resuming",
            )
            .values(status="received")
        )
        await self.db.commit()

    async def list_by_status(self, status: str, limit: int = 50) -> list[WorkflowCallback]:
        """按状态列出回调记录（后台恢复轮询用）。"""
        result = await self.db.execute(
            select(WorkflowCallback)
            .where(WorkflowCallback.status == status)
            .order_by(WorkflowCallback.created_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def list_expired(
        self, now: datetime, limit: int = 50
    ) -> list[WorkflowCallback]:
        """列出已过期的 pending/received 记录（超时扫描用）。"""
        result = await self.db.execute(
            select(WorkflowCallback)
            .where(
                WorkflowCallback.status.in_(("pending", "received")),
                WorkflowCallback.expires_at < now,
            )
            .order_by(WorkflowCallback.expires_at.asc())
            .limit(limit)
        )
        return list(result.scalars().all())
