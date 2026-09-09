"""add workflow_triggers

Revision ID: 8f99284f1e04
Revises: f2991a7c54c6
Create Date: 2026-08-17 12:22:11.092183
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8f99284f1e04'
down_revision: Union[str, None] = 'f2991a7c54c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 仅新增 workflow_triggers 表（已清理 autogenerate 的 UUID 类型反射误报等无关漂移）
    op.create_table('workflow_triggers',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('trigger_type', sa.String(length=32), nullable=False),
    sa.Column('source_type', sa.String(length=64), nullable=False),
    sa.Column('source_status', sa.String(length=32), nullable=False),
    sa.Column('target_workflow', sa.String(length=128), nullable=False),
    sa.Column('param_mapping', sa.JSON(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_workflow_triggers'))
    )
    op.create_index(op.f('ix_workflow_triggers_source_type'), 'workflow_triggers', ['source_type'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_workflow_triggers_source_type'), table_name='workflow_triggers')
    op.drop_table('workflow_triggers')
