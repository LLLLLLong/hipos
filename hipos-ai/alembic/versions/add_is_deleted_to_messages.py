"""add_is_deleted_to_messages

Revision ID: 3a1b2c3d4e5f
Revises: 2d9f160945da
Create Date: 2026-08-06 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '3a1b2c3d4e5f'
down_revision: str | None = '2d9f160945da'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # messages 表加 is_deleted 软删除列
    op.add_column(
        'messages',
        sa.Column('is_deleted', sa.Boolean(), nullable=False,
                  server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column('messages', 'is_deleted')
