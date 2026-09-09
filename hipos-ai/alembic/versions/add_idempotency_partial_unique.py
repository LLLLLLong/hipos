"""add_success_partial_unique_on_connector_idemkey

并发 exactly-once：把 connector_calls 上幂等键的普通单列索引换成
(connector_id, action_code, idempotency_key) 的 success 行部分唯一索引——去重守卫是
check-then-act，同 key 并发双写由该索引在 DB 层判负，败者 IntegrityError 后回查胜者重放。
失败/待回调记录不入唯一（失败必须可重试）；PG 部分索引带 WHERE 限定 success 行。
不改 5e3a1de0a1a2（可能已 apply）；与 model __table_args__ 声明一致。

Revision ID: c2a74d8e9016
Revises: 5e3a1de0a1a2
Create Date: 2026-09-05
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c2a74d8e9016'
down_revision: str | None = '5e3a1de0a1a2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """普通索引换 success 行部分唯一索引。"""
    op.drop_index(op.f('ix_connector_calls_idempotency_key'),
                  table_name='connector_calls')
    op.create_index(
        op.f('uq_connector_calls_success_idemkey'), 'connector_calls',
        ['connector_id', 'action_code', 'idempotency_key'], unique=True,
        postgresql_where=sa.text(
            "status = 'success' AND idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    """回滚：部分唯一索引换回普通单列索引。"""
    op.drop_index(op.f('uq_connector_calls_success_idemkey'),
                  table_name='connector_calls')
    op.create_index(op.f('ix_connector_calls_idempotency_key'),
                    'connector_calls', ['idempotency_key'], unique=False)
