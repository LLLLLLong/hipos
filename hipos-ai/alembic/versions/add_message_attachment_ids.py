"""add_message_attachment_ids

Revision ID: 55bec224b8b7
Revises: b69bebd436d7
Create Date: 2026-08-31 14:34:54.630486
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '55bec224b8b7'
down_revision: Union[str, None] = 'b69bebd436d7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 附件文档 ID 列表（气泡 chip 点击打开用）；autogenerate 会夹杂其他表的
    # index/constraint 噪音，这里手动限定只加 messages.attachment_ids 一列
    op.add_column(
        'messages',
        sa.Column('attachment_ids', sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('messages', 'attachment_ids')
