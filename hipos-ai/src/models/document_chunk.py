"""DocumentChunk ORM 模型 —— 知识库文档切片 + 向量，全量落 document_chunks 表。

切片正文与 embedding 随文档删除由 repository 显式删除（不依赖 DB 外键 CASCADE，
显式控制清理顺序：先清切片与向量，再删文档行）。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class DocumentChunk(Base):
    """文档切片 —— 切块参数快照 + 正文 + 向量（JSON float 数组文本）。"""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint(
            "doc_id", "chunk_index",
            name="uq_document_chunks_doc_id_chunk_index",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    doc_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)          # 切片正文
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)         # JSON float 数组
    chunk_size: Mapped[int | None] = mapped_column(Integer, default=512)       # 切块参数快照
    chunk_overlap: Mapped[int | None] = mapped_column(Integer, default=64)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
