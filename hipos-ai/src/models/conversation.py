"""Conversation + Message ORM 模型 —— 对话会话与消息。

一次对话=一个 Conversation，多条 Message。
软删除通过 is_deleted 布尔字段实现。
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSON, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class Conversation(Base):
    """对话会话 —— 一个用户的一次完整对话上下文。"""

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, default="新对话")
    is_pinned: Mapped[bool | None] = mapped_column(Boolean, default=False)
    is_deleted: Mapped[bool | None] = mapped_column(Boolean, default=False)
    message_count: Mapped[int | None] = mapped_column(Integer, default=0)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    user = relationship("User", back_populates="conversations")
    messages = relationship(
        "Message", back_populates="conversation", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Conversation {self.title!r} ({self.id})>"


class Message(Base):
    """对话消息 —— 一条用户或 AI 发送的消息。"""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 思考过程（agent 模式 think 步骤拼接；纯 LLM 路径不含）
    think_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 思考耗时（秒）：首个思考 → 首个可见产出（content/工具）的墙钟差；存量与无思考 NULL
    think_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 工具轨迹步骤（前端 AgentStep 形状：seq/action/tool/args/result/artifact/url）
    steps = mapped_column(JSON, default=list)
    attachments = mapped_column(JSON, default=list)
    # 附件文档 ID（随用户消息持久化，气泡 chip 点击打开用；迁移前历史为空）
    attachment_ids = mapped_column(JSON, default=list)
    citations = mapped_column(JSON, default=list)
    is_deleted: Mapped[bool | None] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    # 会话内单调递增序号：user=N、assistant=N+1，读取按序即正确时间线。
    # 同一对消息在同一事务写入、created_at 同为事务时间戳，必须靠 seq 而非时间定序。
    # 可空：加列前存量数据由迁移 backfill 赋序；未 backfill 时读取端回退 created_at 兜底。
    seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 质量归属：生成模型名 / 产出通道（agent_mode 子流程="analysis"，纯 LLM=NULL）。
    # 仅 assistant 消息落值（user 消息恒 NULL）；加列前存量不可追溯 → NULL（不编造回填）。
    # 维度仅供后台质量聚合下钻，不回显前端聊天契约。
    model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent: Mapped[str | None] = mapped_column(String(32), nullable=True)

    conversation = relationship("Conversation", back_populates="messages")

    def __repr__(self) -> str:
        """模型调试表示。"""
        preview = self.content[:50] if self.content else ""
        return f"<Message {self.role!r}: {preview!r}>"
