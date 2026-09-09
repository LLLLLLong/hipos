"""add skill_executions (skill activation telemetry)

Revision ID: f08ea386aa1a
Revises: e6dab871eb13
Create Date: 2026-09-04 13:39:09.735518
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f08ea386aa1a'
down_revision: Union[str, None] = 'e6dab871eb13'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 技能执行埋点表（只写不改的事件日志；skill_id 冗余免 join 统计）。
    # 手写精简迁移：autogenerate 会混入与本次无关的 schema drift（各表 code 列
    # 由 unique 约束迁索引、skills.entry_point 删除等），不得纳入本任务范围。
    op.create_table('skill_executions',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('skill_id', sa.String(length=64), nullable=False),
    sa.Column('code', sa.String(length=64), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('user_id', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_skill_executions'))
    )
    op.create_index(op.f('ix_skill_executions_created_at'), 'skill_executions', ['created_at'], unique=False)
    op.create_index(op.f('ix_skill_executions_skill_id'), 'skill_executions', ['skill_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_skill_executions_skill_id'), table_name='skill_executions')
    op.drop_index(op.f('ix_skill_executions_created_at'), table_name='skill_executions')
    op.drop_table('skill_executions')
