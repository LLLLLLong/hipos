"""menu parent hierarchy

Revision ID: 3e23c306bb43
Revises: 55bec224b8b7
Create Date: 2026-09-03 18:46:50.476259

为 menus 新增 parent_id / parent_ids 两列承载上级菜单层级。
- parent_id="0"（哨兵）= 顶级；否则为父菜单 id 的 uuid 字符串
- parent_ids 为祖先链（含哨兵不含自身），父变更由 service 级联刷新
server_default='0' 兜底存量行（PG 非空表加 NOT NULL 列须带默认值）。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '3e23c306bb43'
down_revision: str | None = '55bec224b8b7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('menus', sa.Column('parent_id', sa.String(length=36),
                                     nullable=False, server_default='0'))
    op.add_column('menus', sa.Column('parent_ids', sa.String(length=255),
                                     nullable=False, server_default='0'))
    op.create_index(op.f('ix_menus_parent_id'), 'menus', ['parent_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_menus_parent_id'), table_name='menus')
    op.drop_column('menus', 'parent_ids')
    op.drop_column('menus', 'parent_id')
