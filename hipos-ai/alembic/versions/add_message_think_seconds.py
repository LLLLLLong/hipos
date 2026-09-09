"""add think_seconds to messages

Revision ID: 1fa36b5e6099481b
Revises: 4341184d9ee3
Create Date: 2026-09-06 09:15:00.000000

为 messages 表新增 think_seconds 思考耗时列（秒，可空）——纯 LLM / agent 两条
流式路径在首段思考→首个可见产出处打点写入；存量与无思考消息为 NULL。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '1fa36b5e6099481b'
down_revision: str | None = '4341184d9ee3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('messages', sa.Column('think_seconds', sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column('messages', 'think_seconds')
