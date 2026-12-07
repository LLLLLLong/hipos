"""add workflow callbacks

Revision ID: c7d8e9f0a1b2
Revises: 90617b7ff013
Create Date: 2026-12-07 16:10:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c7d8e9f0a1b2'
down_revision: Union[str, None] = '90617b7ff013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'workflow_callbacks',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('execution_id', sa.UUID(), nullable=False),
        sa.Column('workflow_id', sa.UUID(), nullable=False),
        sa.Column('node_id', sa.String(length=64), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('result_status', sa.String(length=16), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('ref', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('callback_count', sa.Integer(), nullable=False),
        sa.Column('last_callback_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ['workflow_id'],
            ['work_flows.id'],
            name=op.f('fk_workflow_callbacks_workflow_id_work_flows'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_workflow_callbacks')),
        sa.UniqueConstraint(
            'execution_id',
            'node_id',
            name=op.f('uq_workflow_callbacks_execution_node'),
        ),
    )
    op.create_index(
        op.f('ix_workflow_callbacks_execution_id'),
        'workflow_callbacks',
        ['execution_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_workflow_callbacks_workflow_id'),
        'workflow_callbacks',
        ['workflow_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_workflow_callbacks_status'),
        'workflow_callbacks',
        ['status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_workflow_callbacks_expires_at'),
        'workflow_callbacks',
        ['expires_at'],
        unique=False,
    )
    op.create_index(
        'ix_workflow_callbacks_status_expires',
        'workflow_callbacks',
        ['status', 'expires_at'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        'ix_workflow_callbacks_status_expires', table_name='workflow_callbacks'
    )
    op.drop_index(
        op.f('ix_workflow_callbacks_expires_at'), table_name='workflow_callbacks'
    )
    op.drop_index(
        op.f('ix_workflow_callbacks_status'), table_name='workflow_callbacks'
    )
    op.drop_index(
        op.f('ix_workflow_callbacks_workflow_id'), table_name='workflow_callbacks'
    )
    op.drop_index(
        op.f('ix_workflow_callbacks_execution_id'), table_name='workflow_callbacks'
    )
    op.drop_table('workflow_callbacks')
