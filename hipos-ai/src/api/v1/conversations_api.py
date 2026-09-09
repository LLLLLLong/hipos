"""对话管理 API —— 列表 / 创建 / 更新 / 删除 / 消息。

GET    /api/v1/conversations          → 对话列表
POST   /api/v1/conversations          → 创建对话
PUT    /api/v1/conversations/{id}     → 重命名/置顶
DELETE /api/v1/conversations/{id}     → 软删除
GET    /api/v1/conversations/{id}/messages → 消息历史
DELETE /api/v1/conversations/{id}/messages → 清空消息
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_optional_user
from src.crud.conversation_repository import ConversationRepository
from src.infra.database import get_db
from src.models.conversation import Conversation, Message
from src.models.user import User
from src.schemas.conversation import ConversationCreate, ConversationUpdate

router = APIRouter(prefix="/conversations", tags=["conversations"])
_AUTH = Depends(get_optional_user)


# ── 辅助 ────────────────────────────────────────────────

async def _uid(db: AsyncSession, user: User | None) -> uuid.UUID:
    """解析当前用户 ID —— 未登录抛 401。"""
    if user:
        return user.id
    raise HTTPException(status_code=401, detail="请先登录")


async def _own(conv_id: uuid.UUID, db: AsyncSession, user: User | None) -> Conversation:
    """获取对话并校验所有权。"""
    uid = await _uid(db, user)
    conv = await db.get(Conversation, conv_id)
    if not conv or conv.is_deleted:
        raise HTTPException(status_code=404, detail="对话不存在")
    if conv.user_id != uid:
        raise HTTPException(status_code=403, detail="无权操作")
    return conv


def _dict(conv: Conversation) -> dict[str, Any]:
    """将 Conversation ORM 对象序列化为列表项字典。"""
    return {
        "id": str(conv.id),
        "title": conv.title or "新对话",
        "is_pinned": bool(getattr(conv, "is_pinned", False)),
        "created_at": conv.created_at.isoformat() if conv.created_at else "",
        "updated_at": conv.updated_at.isoformat() if conv.updated_at else "",
    }


def _msg_dict(m: Message) -> dict[str, Any]:
    """将 Message ORM 对象序列化为消息字典。

    新字段 think_content/steps（agent 模式思考与轨迹）缺失时返回空值，
    兼容迁移前历史消息。
    """
    return {
        "id": str(m.id), "role": m.role, "content": m.content,
        "think_content": m.think_content or "",
        "think_seconds": m.think_seconds,
        "steps": m.steps or [],
        "attachments": m.attachments or [],
        "attachment_ids": m.attachment_ids or [],
        "created_at": m.created_at.isoformat() if m.created_at else "",
    }


_ROLE_ORDER = {"user": 0, "assistant": 1}


def _msg_sort_key(m: Message) -> tuple[int, str, int, str]:
    """消息排序键：seq 主序（会话内单调递增），缺失回退 created_at + role + id。

    seq 由写入端显式分配（user=N、assistant=N+1，见 add_message_pair），同一对消息
    created_at 同为事务时间戳无法区分先后，故以 seq 为准——杜绝 AI 回复排到提问之前。

    未 backfill 的环境（seq 为 NULL，如迁移前或测试直构）全部落到 -1，回退次键：
    created_at 正序，同刻 pair 内 user 恒在 assistant 前，最后 id 兜底保证确定性。
    """
    return (m.seq if m.seq is not None else -1,
            m.created_at.isoformat() if m.created_at else "",
            _ROLE_ORDER.get(m.role, 2), str(m.id))


# ── 端点 ────────────────────────────────────────────────

@router.get("")
async def list_conversations(
    skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> list[dict[str, Any]]:
    """[GET /api/v1/conversations] 当前用户的对话列表（按时间倒序）。需认证。"""
    uid = await _uid(db, user)
    return [_dict(c) for c in await ConversationRepository(db).list_by_user(uid, skip, limit)]


@router.post("", status_code=201)
async def create_conversation(
    data: ConversationCreate,
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> dict[str, Any]:
    """[POST /api/v1/conversations] 创建新对话。需认证。"""
    uid = await _uid(db, user)
    return _dict(await ConversationRepository(db).create(uid, data.model_dump()))


@router.put("/{conv_id}")
async def update_conversation(
    conv_id: uuid.UUID, data: ConversationUpdate,
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> dict[str, Any]:
    """[PUT /api/v1/conversations/{id}] 重命名/置顶对话。校验所有权。"""
    conv = await _own(conv_id, db, user)
    values = {
        k: v for k, v in {"title": data.title, "is_pinned": data.is_pinned}.items()
        if v is not None
    }
    if values:
        await db.execute(
            sql_update(Conversation).where(Conversation.id == conv_id).values(**values)
        )
        await db.flush()
        await db.refresh(conv)
    return {
        "id": str(conv.id),
        "title": conv.title or "新对话",
        "is_pinned": bool(conv.is_pinned),
    }


@router.delete("/{conv_id}", status_code=204)
async def delete_conversation(
    conv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> None:
    """[DELETE /api/v1/conversations/{id}] 软删除对话（标记 is_deleted）。校验所有权。"""
    repo = ConversationRepository(db)
    conv = await _own(conv_id, db, user)
    await repo.soft_delete(conv)


@router.get("/{conv_id}/messages")
async def list_messages(
    conv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> list[dict[str, Any]]:
    """[GET /api/v1/conversations/{id}/messages] 对话消息历史（不含已删除消息）。校验所有权。"""
    uid = await _uid(db, user)
    result = await db.execute(
        select(Conversation)
        .where(Conversation.id == conv_id, Conversation.is_deleted.is_(False))
        .options(selectinload(Conversation.messages))
    )
    conv = result.scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    if conv.user_id != uid:
        raise HTTPException(status_code=403, detail="无权操作")
    # relationship 无序，按 _msg_sort_key（seq 主序；未赋序环境回退时间+role+id）排序，
    # 避免重开对话顺序错乱（同刻事务时间戳无法区分先后，靠显式 seq 落定次序）
    msgs = [m for m in (conv.messages or []) if not m.is_deleted]
    return [_msg_dict(m) for m in sorted(msgs, key=_msg_sort_key)]


@router.delete("/{conv_id}/messages", status_code=204)
async def clear_messages(
    conv_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User | None = _AUTH,
) -> None:
    """[DELETE /api/v1/conversations/{id}/messages] 清空对话消息（软删除全部消息）。校验所有权。"""
    await _own(conv_id, db, user)
    await db.execute(
        sql_update(Message)
        .where(Message.conversation_id == conv_id, Message.is_deleted.is_(False))
        .values(is_deleted=True)
    )
    await db.execute(
        sql_update(Conversation)
        .where(Conversation.id == conv_id)
        .values(message_count=0, last_message_at=None)
    )
    await db.flush()
