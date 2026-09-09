"""add_connectors

Revision ID: f076b2883cd3
Revises: 5f6a7b8c9d0e
Create Date: 2026-08-14 12:25:49.507156
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'f076b2883cd3'
down_revision: str | None = '5f6a7b8c9d0e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 建 connectors（外部系统连接器）与 connector_calls（调用记录）表
    op.create_table('connectors',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('type', sa.String(length=16), nullable=True),
        sa.Column('base_url', sa.String(length=512), nullable=False),
        sa.Column('auth_type', sa.String(length=16), nullable=True),
        sa.Column('auth_config', sa.JSON(), nullable=True),
        sa.Column('field_map', sa.JSON(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_connectors')),
        sa.UniqueConstraint('name', name=op.f('uq_connectors_name'))
    )
    op.create_index(op.f('ix_connectors_name'), 'connectors', ['name'], unique=False)

    op.create_table('connector_calls',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('connector_id', sa.UUID(), nullable=False),
        sa.Column('workflow_id', sa.UUID(), nullable=True),
        sa.Column('execution_id', sa.UUID(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=True),
        sa.Column('request_payload', sa.JSON(), nullable=True),
        sa.Column('response_payload', sa.JSON(), nullable=True),
        sa.Column('http_status', sa.Integer(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.ForeignKeyConstraint(['connector_id'], ['connectors.id'], name=op.f('fk_connector_calls_connector_id_connectors'), ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['execution_id'], ['workflow_executions.id'], name=op.f('fk_connector_calls_execution_id_workflow_executions'), ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['workflow_id'], ['work_flows.id'], name=op.f('fk_connector_calls_workflow_id_work_flows'), ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_connector_calls'))
    )
    op.create_index(op.f('ix_connector_calls_connector_id'), 'connector_calls', ['connector_id'], unique=False)
    op.create_index(op.f('ix_connector_calls_created_at'), 'connector_calls', ['created_at'], unique=False)
    op.create_index(op.f('ix_connector_calls_execution_id'), 'connector_calls', ['execution_id'], unique=False)
    op.create_index(op.f('ix_connector_calls_workflow_id'), 'connector_calls', ['workflow_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_connector_calls_workflow_id'), table_name='connector_calls')
    op.drop_index(op.f('ix_connector_calls_execution_id'), table_name='connector_calls')
    op.drop_index(op.f('ix_connector_calls_created_at'), table_name='connector_calls')
    op.drop_index(op.f('ix_connector_calls_connector_id'), table_name='connector_calls')
    op.drop_table('connector_calls')
    op.drop_index(op.f('ix_connectors_name'), table_name='connectors')
    op.drop_table('connectors')
