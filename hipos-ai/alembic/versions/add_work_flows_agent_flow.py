"""add work_flows table and agent_configs.flow_definition

Revision ID: a16fb3103248
Revises: d4e5f6a7b8c9
Create Date: 2026-08-15 18:15:01.426145
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a16fb3103248'
down_revision: Union[str, None] = 'c3d4e5f6a7b8'  # 前移：workflow_executions/connectors 的 FK 引用 work_flows，须先建
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 补齐 work_flows 表（workflow.py 模型已存在但迁移漏建）
    op.create_table(
        'work_flows',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('code', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('flow_definition', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=16), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_work_flows'))
    )
    op.create_index(op.f('ix_work_flows_code'), 'work_flows', ['code'], unique=True)
    op.create_index(op.f('ix_work_flows_name'), 'work_flows', ['name'], unique=False)

    # 补齐 agent_configs.flow_definition 列（模型已有但迁移漏建）
    op.add_column('agent_configs', sa.Column('flow_definition', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('agent_configs', 'flow_definition')
    op.drop_index(op.f('ix_work_flows_name'), table_name='work_flows')
    op.drop_index(op.f('ix_work_flows_code'), table_name='work_flows')
    op.drop_table('work_flows')
