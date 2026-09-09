"""collection_access ORM —— 集合对外部主体（API Key / Agent SA）的检索授权关联。"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class CollectionAccess(Base):
    """集合授权行 —— 外部主体 principal_id 可检索集合 collection_id 内的文档。"""

    __tablename__ = "collection_access"
    __table_args__ = (
        UniqueConstraint(
            "collection_id", "principal_kind", "principal_id",
            name="uq_collection_access_principal",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    collection_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("collections.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    # principal_kind: api_key | agent_sa（principal_id 指向 api_keys/agent_service_accounts 主键）
    principal_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    principal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())

    def __repr__(self) -> str:
        """模型调试表示。"""
        return (f"<CollectionAccess coll={self.collection_id} "
                f"{self.principal_kind}:{self.principal_id}>")
