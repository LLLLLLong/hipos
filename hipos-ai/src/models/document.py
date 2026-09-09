"""Document ORM 模型 —— 知识库知识库。

文件存本地 uploads/ 目录，元数据 + 提取文本存 DB。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class Document(Base):
    """知识库文档 —— PDF/Word/Markdown/HTML/txt。"""

    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)       # pdf/docx/md/html/txt
    file_size: Mapped[int | None] = mapped_column(Integer, default=0)
    # 切块大小（字符）
    chunk_size: Mapped[int | None] = mapped_column(Integer, default=512)
    # 相邻分块重叠（字符）
    chunk_overlap: Mapped[int | None] = mapped_column(Integer, default=64)
    chunks_total: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    # 分块总数（后台索引进度）
    chunks_indexed: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    # 已嵌入分块数（后台索引进度）
    # 提取后的纯文本（≤100k 字符）
    content: Mapped[str | None] = mapped_column(Text, default="")
    # uploads/ 下的文件名
    file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # indexed / error
    status: Mapped[str | None] = mapped_column(String(16), default="indexed")
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_deleted: Mapped[bool | None] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    collection_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("collections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    user = relationship("User")
    collection = relationship("Collection")

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Document {self.filename!r} ({self.file_type})>"
