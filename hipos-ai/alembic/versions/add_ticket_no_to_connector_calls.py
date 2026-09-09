"""add ticket_no to connector_calls

Revision ID: 5bc443ddd842
Revises: 8f99284f1e04
Create Date: 2026-08-17 14:49:15.996808
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '5bc443ddd842'
down_revision: str | None = '8f99284f1e04'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # connector_calls 表加 ticket_no 关联工单号列（异步回调后回写工单状态）
    op.add_column(
        'connector_calls',
        sa.Column('ticket_no', sa.String(length=32), nullable=True),
    )


def downgrade() -> None:
    op.drop_column('connector_calls', 'ticket_no')
