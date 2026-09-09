"""menu_create

Revision ID: b3c4d5e6f70b
Revises: b3c4d5e6f70a
Create Date: 2026-08-18 18:00:00.000000

新建 menus 表 —— 侧边栏菜单数据入库，驱动前端导航。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b3c4d5e6f70b'
down_revision: str | None = 'b3c4d5e6f70a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('menus',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('serial', sa.String(length=64), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('path', sa.String(length=128), nullable=False),
        sa.Column('icon', sa.String(length=64), nullable=False),
        sa.Column('sort_order', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_menus')),
        sa.UniqueConstraint('serial', name=op.f('uq_menus_serial')),
        sa.UniqueConstraint('code', name=op.f('uq_menus_code')),
    )
    op.create_index(op.f('ix_menus_serial'), 'menus', ['serial'], unique=False)
    op.create_index(op.f('ix_menus_code'), 'menus', ['code'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_menus_serial'), table_name='menus')
    op.drop_index(op.f('ix_menus_code'), table_name='menus')
    op.drop_table('menus')
