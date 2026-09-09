"""add connector_action_grants (流程动作预授权表)

默认只读：connector 动作 danger ∈ {write, destructive} 真实外呼前须命中本表 grant
且 max_danger 覆盖动作 danger。grant 以 (workflow_id, connector_id, action_code) 唯一——
workflow 维度授权统一覆盖有主体（manual/webhook/customer_service）与无主体
（schedule/status_change）全部触发面；action_code 为语义键（不挂 action FK，动作删除不级联）。

Revision ID: 95ba15850d09
Revises: 6e4f0d8a2c71
Create Date: 2026-09-05
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '95ba15850d09'
down_revision: str | None = '6e4f0d8a2c71'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """建流程动作预授权表 + (workflow, connector, action) 唯一约束。"""
    op.create_table(
        'connector_action_grants',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('workflow_id', sa.Uuid(), nullable=False),
        sa.Column('connector_id', sa.Uuid(), nullable=False),
        sa.Column('action_code', sa.String(length=64), nullable=False),
        sa.Column('max_danger', sa.String(length=16), nullable=False),
        sa.Column('created_at', sa.DateTime(),
                  server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.CheckConstraint(
            "max_danger IN ('read', 'write', 'destructive')", name='max_danger',
        ),
        sa.ForeignKeyConstraint(
            ['connector_id'], ['connectors.id'],
            name=op.f('fk_connector_action_grants_connector_id_connectors'),
            ondelete='CASCADE',
        ),
        sa.ForeignKeyConstraint(
            ['workflow_id'], ['work_flows.id'],
            name=op.f('fk_connector_action_grants_workflow_id_work_flows'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_connector_action_grants')),
        sa.UniqueConstraint(
            'workflow_id', 'connector_id', 'action_code',
            name='uq_connector_action_grants_wf_conn_act',
        ),
    )
    op.create_index(
        op.f('ix_connector_action_grants_connector_id'), 'connector_action_grants',
        ['connector_id'], unique=False,
    )
    op.create_index(
        op.f('ix_connector_action_grants_workflow_id'), 'connector_action_grants',
        ['workflow_id'], unique=False,
    )
    op.create_index(
        op.f('ix_connector_action_grants_created_at'), 'connector_action_grants',
        ['created_at'], unique=False,
    )


def downgrade() -> None:
    """回滚：删授权表（含各索引）。"""
    op.drop_index(
        op.f('ix_connector_action_grants_created_at'), table_name='connector_action_grants'
    )
    op.drop_index(
        op.f('ix_connector_action_grants_workflow_id'), table_name='connector_action_grants'
    )
    op.drop_index(
        op.f('ix_connector_action_grants_connector_id'), table_name='connector_action_grants'
    )
    op.drop_table('connector_action_grants')
