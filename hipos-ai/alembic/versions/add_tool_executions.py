"""add tool_executions (tool activation telemetry)

Revision ID: d4c069c80c7e
Revises: f08ea386aa1a
Create Date: 2026-09-04 15:10:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4c069c80c7e'
down_revision: str | None = 'f08ea386aa1a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 工具执行埋点表（只写不改的事件日志；tool_name/source 冗余免 join 统计）。
    # 手写精简迁移：autogenerate 会混入与本次无关的 schema drift，不得纳入本任务范围。
    op.create_table('tool_executions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('tool_name', sa.String(length=64), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('task_id', sa.String(length=64), nullable=True),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_tool_executions'))
    )
    op.create_index(
        op.f('ix_tool_executions_tool_name'), 'tool_executions', ['tool_name'], unique=False,
    )
    op.create_index(
        op.f('ix_tool_executions_user_id'), 'tool_executions', ['user_id'], unique=False,
    )
    op.create_index(
        op.f('ix_tool_executions_created_at'), 'tool_executions', ['created_at'], unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_tool_executions_created_at'), table_name='tool_executions')
    op.drop_index(op.f('ix_tool_executions_user_id'), table_name='tool_executions')
    op.drop_index(op.f('ix_tool_executions_tool_name'), table_name='tool_executions')
    op.drop_table('tool_executions')
