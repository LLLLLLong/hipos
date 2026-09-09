"""prompt_add_code

Revision ID: f6a7b8c91303
Revises: e5f6a7b90302
Create Date: 2026-08-18 15:40:00.000000

为 prompt_templates 表新增业务编号 code（必填、全局唯一）。
存量行按名称大写回填（截断至 64），保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'f6a7b8c91303'
down_revision: str | None = 'e5f6a7b90302'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('prompt_templates') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：PRM-{名称大写}（截断至 64 保证长度约束）
    op.execute(
        "UPDATE prompt_templates SET code = "
        "SUBSTR('PRM-' || UPPER(name), 1, 64) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引
    with op.batch_alter_table('prompt_templates') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_prompt_templates_code', ['code'])
        batch_op.create_index('ix_prompt_templates_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('prompt_templates') as batch_op:
        batch_op.drop_column('code')
