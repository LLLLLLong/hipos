"""ConversationRepository —— 对话与消息数据访问层。"""

import uuid
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.conversation import Conversation, Message


class ConversationRepository:
    """对话数据访问仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化对话仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def get_by_id(self, conv_id: uuid.UUID) -> Conversation | None:
        """按 ID 获取单个对话（含预加载的消息列表，排除已删除）。

        Args:
            conv_id: 对话 UUID。

        Returns:
            Conversation 实例（已预加载 messages），不存在返回 None。
        """
        result = await self.db.execute(
            select(Conversation)
            .where(Conversation.id == conv_id, Conversation.is_deleted.is_(False))
            .options(selectinload(Conversation.messages))
        )
        return result.scalar_one_or_none()

    async def create(
        self, user_id: uuid.UUID, data: dict[str, Any]
    ) -> Conversation:
        """创建新对话。

        Args:
            user_id: 所属用户 UUID。
            data: 对话创建数据 dict（含 title）。

        Returns:
            持久化后的 Conversation 实例。
        """
        conv = Conversation(
            user_id=user_id,
            title=data["title"],
        )
        self.db.add(conv)
        await self.db.flush()
        return conv

    async def update_title(self, conv_id: uuid.UUID, title: str) -> None:
        """更新对话标题。

        Args:
            conv_id: 对话 UUID。
            title: 新标题。
        """
        await self.db.execute(
            update(Conversation)
            .where(Conversation.id == conv_id)
            .values(title=title, updated_at=func.now())
        )
        await self.db.flush()

    async def soft_delete(self, conv: Conversation) -> None:
        """软删除对话（标记 is_deleted 为 True）。

        Args:
            conv: 待删除的 Conversation 实例。
        """
        conv.is_deleted = True
        await self.db.flush()

    async def list_by_user(
        self,
        user_id: uuid.UUID,
        skip: int = 0,
        limit: int = 50,
    ) -> list[Conversation]:
        """分页查询指定用户的对话列表，按更新时间倒序。

        Args:
            user_id: 用户 UUID。
            skip: 跳过的记录数。
            limit: 每页条数。

        Returns:
            Conversation 列表。
        """
        result = await self.db.execute(
            select(Conversation)
            .where(
                Conversation.user_id == user_id,
                Conversation.is_deleted.is_(False),
            )
            .order_by(Conversation.updated_at.desc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    # ── 消息操作 ────────────────────────────────────────

    async def add_message_pair(
        self,
        conv_id: uuid.UUID,
        user_text: str,
        assistant_text: str,
        think_content: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        attachments: list[str] | None = None,
        attachment_ids: list[str] | None = None,
        model: str | None = None,
        agent: str | None = None,
        think_seconds: float | None = None,
    ) -> tuple[Message, Message]:
        """原子写入用户消息 + AI 回复。

        think_content/steps 为 AI 回复的思考过程与工具轨迹（agent 模式），
        attachments 为附件文件名（写入用户消息，气泡底部小标签展示），
        attachment_ids 为附件文档 ID（chip 点击打开用），
        空值保存为空，历史消息兼容展示。
        model/agent 为质量归属，仅落 assistant 消息（user 消息恒 NULL）。
        think_seconds 为思考耗时，仅落 assistant 消息（user 消息恒 NULL）。

        使用 savepoint 确保两条消息和 conversation 计数更新的原子性——
        要么全部写入，要么全部不写入。
        """
        async with self.db.begin_nested():
            # 锁会话行串行化同会话写入：两并发请求若同读 max(seq) 会分到同一序号
            # （seq 决定消息顺序，撞号即错序）。锁至外层事务提交才释放。
            await self.db.execute(
                select(Conversation.id)
                .where(Conversation.id == conv_id)
                .with_for_update()
            )
            max_seq = (
                await self.db.execute(
                    select(func.max(Message.seq)).where(
                        Message.conversation_id == conv_id
                    )
                )
            ).scalar_one()
            # 空会话从 0 起（首对消息 seq=1,2）；soft 删除消息占位不回收，序号单调递增
            base = max_seq if max_seq is not None else 0
            # 顺序由 seq 显式落定：user=N、assistant=N+1，读取按序即正确时间线。
            # 不依赖 created_at（同事务 pair 时间戳相同）；软删消息占位不回收，序号单调递增。
            user_msg = Message(
                conversation_id=conv_id,
                role="user",
                content=user_text,
                seq=base + 1,
                attachments=attachments or [],
                attachment_ids=attachment_ids or [],
                citations=[],
            )
            ai_msg = Message(
                conversation_id=conv_id,
                role="assistant",
                content=assistant_text,
                seq=base + 2,
                think_content=think_content,
                steps=steps or [],
                attachments=[],
                citations=[],
                model=model,
                agent=agent,
                think_seconds=think_seconds,
            )
            self.db.add(user_msg)
            self.db.add(ai_msg)

            await self.db.execute(
                update(Conversation)
                .where(Conversation.id == conv_id)
                .values(
                    message_count=Conversation.message_count + 2,
                    last_message_at=func.now(),
                    updated_at=func.now(),
                )
            )

            await self.db.flush()
        return user_msg, ai_msg
