"""enrich_skills_table

Revision ID: 68180aa13629
Revises: 951c6305a89f
Create Date: 2026-08-06 11:30:17.433601
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '68180aa13629'
down_revision: str | None = '951c6305a89f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # skills 表扩展：新增 skill_id/type/system_prompt/is_installed/variables/few_shots/tags 等列
    with op.batch_alter_table('skills') as batch_op:
        batch_op.alter_column('name', existing_type=sa.String(64), nullable=False)
        batch_op.add_column(sa.Column('skill_id', sa.String(64), nullable=True))
        batch_op.create_index('ix_skills_skill_id', ['skill_id'], unique=True)
        batch_op.add_column(sa.Column('type', sa.String(32), server_default='system'))
        batch_op.add_column(sa.Column('system_prompt', sa.Text(), server_default=''))
        batch_op.add_column(sa.Column('is_installed', sa.Boolean(), server_default=sa.true()))
        batch_op.add_column(sa.Column('is_active', sa.Boolean(), server_default=sa.true()))
        batch_op.add_column(sa.Column('variables', sa.JSON(), server_default='[]'))
        batch_op.add_column(sa.Column('few_shots', sa.JSON(), server_default='[]'))
        batch_op.add_column(sa.Column('tags', sa.JSON(), server_default='[]'))
        batch_op.add_column(sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)')))


def downgrade() -> None:
    with op.batch_alter_table('skills') as batch_op:
        batch_op.drop_column('updated_at')
        batch_op.drop_column('tags')
        batch_op.drop_column('few_shots')
        batch_op.drop_column('variables')
        batch_op.drop_column('is_active')
        batch_op.drop_column('is_installed')
        batch_op.drop_column('system_prompt')
        batch_op.drop_column('type')
        batch_op.drop_index('ix_skills_skill_id')
        batch_op.drop_column('skill_id')
