"""WebhookDelivery 模型 —— 进站 webhook 投递去重登记（at-least-once 消费）。"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class WebhookDelivery(Base):
    """一次进站事件投递的去重登记。

    唯一键 (workflow_id, dedup_key)：同一流程对同一逻辑事件只消费一次。去重守卫是
    reserve-then-run（登记先行提交再执行流程），并发重投由该唯一索引判负——败者
    IntegrityError 后回读胜者，幂等返回原触发结果、不再二次触发流程。
    """

    __tablename__ = "webhook_deliveries"
    __table_args__ = (
        Index("uq_webhook_deliveries_wf_key", "workflow_id", "dedup_key", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workflow_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("work_flows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # 去重信号：client 幂等键 sha256[:32]（header）或规范化请求体 hash[:32]（body_hash）
    dedup_key: Mapped[str] = mapped_column(String(64), nullable=False)
    key_source: Mapped[str | None] = mapped_column(String(16), default="body_hash")
    # 触发完成后回填最终响应（重放原样返回）；null = 已登记处理中，不再重跑
    response_payload = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<WebhookDelivery {self.workflow_id} {self.dedup_key}>"
