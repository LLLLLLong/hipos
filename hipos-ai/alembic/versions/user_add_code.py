"""user_add_code

Revision ID: b3c4d5e6f708
Revises: a7b8c9d01404
Create Date: 2026-08-18 17:00:00.000000

为 users 表新增业务编号 code（必填、全局唯一，格式 USR-YYYYMMDD-XXXX）。
存量行按 username 大写回填，保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b3c4d5e6f708'
down_revision: str | None = 'a7b8c9d01404'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('users') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：USR-{username 大写}（username 唯一保证唯一）
    op.execute(
        "UPDATE users SET code = 'USR-' || UPPER(username) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引（与 username 列保持一致的模式）
    with op.batch_alter_table('users') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_users_code', ['code'])
        batch_op.create_index('ix_users_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('users') as batch_op:
        batch_op.drop_column('code')
