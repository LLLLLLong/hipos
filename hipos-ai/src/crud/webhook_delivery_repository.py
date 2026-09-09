"""WebhookDeliveryRepository —— 进站投递去重登记数据访问层。"""

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.webhook_delivery import WebhookDelivery


class WebhookDeliveryRepository:
    """进站投递去重表数据访问层。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def get_by_key(
        self, workflow_id: uuid.UUID, dedup_key: str
    ) -> WebhookDelivery | None:
        """按 (流程, 去重键) 查既有投递（回读原响应供幂等重放）。"""
        r = await self.db.execute(
            select(WebhookDelivery).where(
                WebhookDelivery.workflow_id == workflow_id,
                WebhookDelivery.dedup_key == dedup_key,
            )
        )
        return r.scalars().first()

    async def reserve(
        self, workflow_id: uuid.UUID, dedup_key: str, key_source: str
    ) -> tuple[WebhookDelivery | None, bool]:
        """登记一次投递：新键返回 (新行, False)；撞唯一约束返回 (既有行, True)。

        并发重投由 (workflow_id, dedup_key) 唯一索引判负——败者 rollback 后回读
        胜者登记，保证同键不会有两路同时执行流程。
        """
        delivery = WebhookDelivery(
            workflow_id=workflow_id, dedup_key=dedup_key, key_source=key_source
        )
        self.db.add(delivery)
        try:
            await self.db.flush()
        except IntegrityError:
            await self.db.rollback()
            return await self.get_by_key(workflow_id, dedup_key), True
        return delivery, False
