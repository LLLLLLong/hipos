"""add menu_id to permissions

Revision ID: c4d5e6f7a8b9
Revises: b3c4d5e6f70b
Create Date: 2026-08-18 19:10:00.000000

permissions 增加可空外键 menu_id → menus.id，并把存量 menu:{code} 可见性
权限回填为对应菜单 id —— 把"menu:" + code 的字符串软链接正式化为 DB 外键。
menu:write 等动作权限因 menus 无 code='write' 自然保持 NULL。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'c4d5e6f7a8b9'
down_revision: str | None = 'b3c4d5e6f70b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('permissions') as batch_op:
        batch_op.add_column(sa.Column('menu_id', sa.UUID(), nullable=True))
        batch_op.create_foreign_key(
            op.f('fk_permissions_menu_id_menus'), 'menus', ['menu_id'], ['id'])
        batch_op.create_index(op.f('ix_permissions_menu_id'), ['menu_id'], unique=False)

    # 回填：menu:{code} → menus.code 对应菜单 id（substr(code,6) 去掉 "menu:" 前缀）
    op.execute(
        "UPDATE permissions SET menu_id = "
        "(SELECT m.id FROM menus m WHERE m.code = substr(permissions.code, 6)) "
        "WHERE code LIKE 'menu:%'"
    )


def downgrade() -> None:
    with op.batch_alter_table('permissions') as batch_op:
        batch_op.drop_index(op.f('ix_permissions_menu_id'))
        batch_op.drop_constraint(op.f('fk_permissions_menu_id_menus'), type_='foreignkey')
        batch_op.drop_column('menu_id')
