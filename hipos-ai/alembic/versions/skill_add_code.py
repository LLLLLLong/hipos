"""skill_add_code

Revision ID: c3d4e5f60102
Revises: b1c2d3e4f501
Create Date: 2026-08-18 14:45:00.000000

为 skills 表新增业务编号 code（必填、全局唯一）。
存量行按 skill_id 去前缀大写回填，保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'c3d4e5f60102'
down_revision: str | None = 'b1c2d3e4f501'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('skills') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：SKL- + 去掉 "sk-" 前缀后的大写 hex（skill_id 唯一保证唯一）
    op.execute(
        "UPDATE skills SET code = 'SKL-' || UPPER(substr(skill_id, 4)) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引（与 skill_id 列保持一致的模式）
    with op.batch_alter_table('skills') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_skills_code', ['code'])
        batch_op.create_index('ix_skills_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('skills') as batch_op:
        batch_op.drop_column('code')
