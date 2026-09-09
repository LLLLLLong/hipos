"""doc_add_code

Revision ID: e5f6a7b90302
Revises: c3d4e5f60102
Create Date: 2026-08-18 15:20:00.000000

为 documents 表新增业务编号 code（必填、全局唯一）。
存量行按上传日期 + UUID 前 4 位大写回填，保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'e5f6a7b90302'
down_revision: str | None = 'c3d4e5f60102'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('documents') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：DOC-{上传日期YYYYMMDD}-{UUID 去连字符前 4 位大写}
    #    PG：timestamp 用 to_char 取日；UUID 须 CAST AS TEXT 才能去连字符
    date_expr = "to_char(created_at, 'YYYYMMDD')"
    id_expr = "SUBSTR(REPLACE(CAST(id AS TEXT), '-', ''), 1, 4)"
    op.execute(
        f"UPDATE documents SET code = 'DOC-' || {date_expr} || '-' || UPPER({id_expr}) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引
    with op.batch_alter_table('documents') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_documents_code', ['code'])
        batch_op.create_index('ix_documents_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('documents') as batch_op:
        batch_op.drop_column('code')
