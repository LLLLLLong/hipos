"""drop skill_execution_logs table (dead model removed)

Revision ID: c86e6ac427d6
Revises: 142a71dfed8c
Create Date: 2026-08-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c86e6ac427d6'
down_revision: Union[str, None] = '142a71dfed8c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index(op.f('ix_skill_execution_logs_created_at'), table_name='skill_execution_logs')
    op.drop_index(op.f('ix_skill_execution_logs_skill_name'), table_name='skill_execution_logs')
    op.drop_table('skill_execution_logs')


def downgrade() -> None:
    op.create_table('skill_execution_logs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('skill_name', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=True),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.Column('output', sa.Text(), nullable=True),
    sa.Column('error', sa.String(length=1024), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_skill_execution_logs'))
    )
    op.create_index(op.f('ix_skill_execution_logs_skill_name'), 'skill_execution_logs', ['skill_name'], unique=False)
    op.create_index(op.f('ix_skill_execution_logs_created_at'), 'skill_execution_logs', ['created_at'], unique=False)
