"""add_idempotency_key_to_connector_calls

出站幂等：connector_calls 补 idempotency_key 可空列 + 普通索引。
可空非唯一——幂等去重靠运行时查既有成功记录，不靠 DB 约束兜底（避免误伤合法同键并发）。
手裁自 autogenerate（其余为预存唯一约束/索引表示漂移噪音，非本次改动）。

Revision ID: 5e3a1de0a1a2
Revises: 2956c48ace5d
Create Date: 2026-09-05
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '5e3a1de0a1a2'
down_revision: str | None = '2956c48ace5d'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """connector_calls 补幂等键列与普通索引。"""
    op.add_column(
        'connector_calls', sa.Column('idempotency_key', sa.String(length=64), nullable=True)
    )
    op.create_index(
        op.f('ix_connector_calls_idempotency_key'), 'connector_calls',
        ['idempotency_key'], unique=False,
    )


def downgrade() -> None:
    """回滚：删索引与列。"""
    op.drop_index(op.f('ix_connector_calls_idempotency_key'), table_name='connector_calls')
    op.drop_column('connector_calls', 'idempotency_key')
