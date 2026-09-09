"""model_add_code

Revision ID: a7b8c9d01404
Revises: f6a7b8c91303
Create Date: 2026-08-18 16:20:00.000000

为 model_configs 表新增业务编号 code（必填、全局唯一，格式 MDL-XXXX 不含日期）。
存量行按 model_id 大写回填（截断至 64），保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'a7b8c9d01404'
down_revision: str | None = 'f6a7b8c91303'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('model_configs') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：MDL-{model_id 大写}（截断至 64 保证长度约束）
    op.execute(
        "UPDATE model_configs SET code = "
        "SUBSTR('MDL-' || UPPER(model_id), 1, 64) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引
    with op.batch_alter_table('model_configs') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_model_configs_code', ['code'])
        batch_op.create_index('ix_model_configs_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('model_configs') as batch_op:
        batch_op.drop_column('code')
