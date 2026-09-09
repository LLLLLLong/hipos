"""add idempotency_key to tickets

Revision ID: f1fc913167df
Revises: 5bc443ddd842
Create Date: 2026-08-17 15:06:57.390629
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'f1fc913167df'
down_revision: str | None = '5bc443ddd842'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # tickets 加幂等键列 + 唯一索引（nullable，未传 key 多行不冲突）
    # 已清理 autogenerate 的 UUID 类型反射误报等无关漂移，仅保留 idempotency_key 改动
    op.add_column(
        'tickets',
        sa.Column('idempotency_key', sa.String(length=64), nullable=True),
    )
    op.create_index(
        op.f('ix_tickets_idempotency_key'), 'tickets', ['idempotency_key'], unique=True
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_tickets_idempotency_key'), table_name='tickets')
    op.drop_column('tickets', 'idempotency_key')
