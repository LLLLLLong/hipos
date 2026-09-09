"""permission_add_code

Revision ID: b3c4d5e6f70a
Revises: b3c4d5e6f709
Create Date: 2026-08-18 17:10:00.000000

为 permissions 表新增业务编号 serial（必填、全局唯一，格式 PER-YYYYMMDD-XXXX）。
⚠️ 权限表已有 code 列存 RBAC 权限码（如 menu:dashboard），编号列使用新字段名 serial。
存量行按 code 大写回填，保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b3c4d5e6f70a'
down_revision: str | None = 'b3c4d5e6f709'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('permissions') as batch_op:
        batch_op.add_column(sa.Column('serial', sa.String(length=64), nullable=True))

    # 2. 回填存量行：PER-{code 大写}（code 唯一保证唯一）
    op.execute(
        "UPDATE permissions SET serial = 'PER-' || UPPER(code) "
        "WHERE serial IS NULL OR serial = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引（与 code 列保持一致的模式）
    with op.batch_alter_table('permissions') as batch_op:
        batch_op.alter_column(
            'serial', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_permissions_serial', ['serial'])
        batch_op.create_index('ix_permissions_serial', ['serial'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 serial 列及其唯一约束/索引
    with op.batch_alter_table('permissions') as batch_op:
        batch_op.drop_column('serial')
