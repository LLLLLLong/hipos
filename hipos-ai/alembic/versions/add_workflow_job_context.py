"""add workflow job context

Revision ID: 8d63afb87e70
Revises: 90617b7ff013
Create Date: 2026-12-07 15:44:23.584061

只新增 workflow_job_contexts 表；autogenerate 检测到的其它历史模型漂移不属于本次改动，
已从迁移中剔除。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8d63afb87e70'
down_revision: Union[str, None] = '90617b7ff013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'workflow_job_contexts',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('job_id', sa.String(length=64), nullable=False),
        sa.Column('workflow_id', sa.UUID(), nullable=False),
        sa.Column('parent_execution_id', sa.UUID(), nullable=True),
        sa.Column('context', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=False),
        sa.Column('callback_count', sa.Integer(), nullable=False),
        sa.Column('last_callback_at', sa.DateTime(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(
            ['workflow_id'],
            ['work_flows.id'],
            name=op.f('fk_workflow_job_contexts_workflow_id_work_flows'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_workflow_job_contexts')),
    )
    op.create_index(
        op.f('ix_workflow_job_contexts_job_id'),
        'workflow_job_contexts',
        ['job_id'],
        unique=True,
    )
    op.create_index(
        op.f('ix_workflow_job_contexts_parent_execution_id'),
        'workflow_job_contexts',
        ['parent_execution_id'],
        unique=False,
    )
    op.create_index(
        op.f('ix_workflow_job_contexts_status'),
        'workflow_job_contexts',
        ['status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_workflow_job_contexts_workflow_id'),
        'workflow_job_contexts',
        ['workflow_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f('ix_workflow_job_contexts_workflow_id'),
        table_name='workflow_job_contexts',
    )
    op.drop_index(
        op.f('ix_workflow_job_contexts_status'),
        table_name='workflow_job_contexts',
    )
    op.drop_index(
        op.f('ix_workflow_job_contexts_parent_execution_id'),
        table_name='workflow_job_contexts',
    )
    op.drop_index(
        op.f('ix_workflow_job_contexts_job_id'),
        table_name='workflow_job_contexts',
    )
    op.drop_table('workflow_job_contexts')
