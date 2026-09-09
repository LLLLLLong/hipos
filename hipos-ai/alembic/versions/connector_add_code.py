"""connector_add_code

Revision ID: a499d4d50632
Revises: 9deeb0069e14
Create Date: 2026-08-18 12:59:18.291344

为 connectors 表新增业务编号 code（必填、全局唯一）。
存量行按 id 前缀回填，保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'a499d4d50632'
down_revision: str | None = '9deeb0069e14'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('connectors') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：基于 id 前缀生成唯一编号（CONN-xxxxxxxx）
    op.execute(
        "UPDATE connectors SET code = 'CONN-' || "
        "substr(replace(CAST(id AS TEXT), '-', ''), 1, 8) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引（与 name 列保持一致的模式）
    with op.batch_alter_table('connectors') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_connectors_code', ['code'])
        batch_op.create_index('ix_connectors_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('connectors') as batch_op:
        batch_op.drop_column('code')
