"""add_connector_callback_token

Revision ID: d4e5f6a7b8c9
Revises: f076b2883cd3
Create Date: 2026-08-14 13:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'd4e5f6a7b8c9'
down_revision: str | None = 'f076b2883cd3'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # connector_calls 表加 callback_token 回调令牌列（公开回调鉴权）
    op.add_column(
        'connector_calls',
        sa.Column('callback_token', sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('connector_calls', 'callback_token')
