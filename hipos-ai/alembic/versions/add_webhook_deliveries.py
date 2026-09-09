"""add webhook_deliveries (进站 at-least-once 投递去重表)

新表 webhook_deliveries：(workflow_id, dedup_key) 唯一——reserve-before-run 登记先行
提交，同键并发重复投递由该唯一索引判负，败者回读胜者幂等返回原触发结果、
不再二次触发流程（与 connector_calls 的出站幂等 success 部分唯一索引同思路，但此表
对同键永久唯一——webhook 重放属于同一逻辑事件，不设状态子集）。

Revision ID: 6e4f0d8a2c71
Revises: c2a74d8e9016
Create Date: 2026-09-05
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '6e4f0d8a2c71'
down_revision: str | None = 'c2a74d8e9016'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """建进站投递去重表 + (workflow_id, dedup_key) 唯一索引。"""
    op.create_table(
        'webhook_deliveries',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('workflow_id', sa.Uuid(), nullable=True),
        sa.Column('dedup_key', sa.String(length=64), nullable=False),
        sa.Column('key_source', sa.String(length=16), nullable=True),
        sa.Column('response_payload', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(),
                  server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.ForeignKeyConstraint(
            ['workflow_id'], ['work_flows.id'],
            name=op.f('fk_webhook_deliveries_workflow_id_work_flows'),
            ondelete='SET NULL',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_webhook_deliveries')),
    )
    op.create_index(
        op.f('uq_webhook_deliveries_wf_key'), 'webhook_deliveries',
        ['workflow_id', 'dedup_key'], unique=True,
    )
    op.create_index(
        op.f('ix_webhook_deliveries_workflow_id'), 'webhook_deliveries',
        ['workflow_id'], unique=False,
    )
    op.create_index(
        op.f('ix_webhook_deliveries_created_at'), 'webhook_deliveries',
        ['created_at'], unique=False,
    )


def downgrade() -> None:
    """回滚：删去重表（含各索引）。"""
    op.drop_index(op.f('ix_webhook_deliveries_created_at'), table_name='webhook_deliveries')
    op.drop_index(op.f('ix_webhook_deliveries_workflow_id'), table_name='webhook_deliveries')
    op.drop_index(op.f('uq_webhook_deliveries_wf_key'), table_name='webhook_deliveries')
    op.drop_table('webhook_deliveries')
