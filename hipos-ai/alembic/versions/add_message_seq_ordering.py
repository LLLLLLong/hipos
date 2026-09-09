"""add_message_seq_ordering

为 messages 新增会话内排序字段 seq，并对存量数据按当前稳定顺序 backfill 赋序。

背景：同一对 user/assistant 消息在同一事务写入，created_at 同为事务时间戳
（server_default now()），无法用时间区分先后。seq 为写入端显式分配（user=N、
assistant=N+1），读取按 seq 排序即正确时间线，取代依赖随机 uuid / role 猜测的兜底。

Revision ID: 70d0ea275f4f
Revises: 329983ef0c96
Create Date: 2026-09-04 16:15:59.851770
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '70d0ea275f4f'
down_revision: Union[str, None] = '329983ef0c96'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# 存量数据赋序的稳定键：同一事务 pair 同刻 → user 恒在 assistant 前；再按 id 保证确定。
# 用 COALESCE 把 NULL created_at 归一为 epoch：PG 的 ORDER BY ASC 默认 NULL 排末尾，需先赋最早序号。
_BACKFILL_SEQ_SQL = """
UPDATE messages SET seq = ranked.rn
FROM (
    SELECT id, row_number() OVER (
        PARTITION BY conversation_id
        ORDER BY COALESCE(created_at, '1970-01-01 00:00:00'),
                 CASE role WHEN 'user' THEN 0 WHEN 'assistant' THEN 1 ELSE 2 END,
                 id
    ) AS rn
    FROM messages
) ranked
WHERE messages.id = ranked.id
"""


def upgrade() -> None:
    """加 seq 列并 backfill：每会话按稳定顺序赋 1..N（含软删消息占位，序号不回收）。"""
    op.add_column('messages', sa.Column('seq', sa.Integer(), nullable=True))
    op.execute(_BACKFILL_SEQ_SQL)


def downgrade() -> None:
    """回滚：仅移除 seq 列（backfill 不可逆，数据顺序由读取端兜底重建）。"""
    op.drop_column('messages', 'seq')
