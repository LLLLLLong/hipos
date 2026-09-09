"""add collection_access table

检索访问边界（双层可见性模型）：
- collection_access 关联表记录「集合 → 外部主体（API Key / Agent SA）」的检索授权
- 唯一约束 (collection_id, principal_kind, principal_id)
- principal_id 无外键（多态指向 api_keys.id / agent_service_accounts.id）
- collection 删除时级联清授权行

Revision ID: 7a1f9c3e2b40
Revises: 70d0ea275f4f
Create Date: 2026-09-04 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '7a1f9c3e2b40'
down_revision: str | None = '70d0ea275f4f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'collection_access',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('collection_id', sa.UUID(), nullable=False),
        sa.Column('principal_kind', sa.String(length=16), nullable=False),
        sa.Column('principal_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.ForeignKeyConstraint(
            ['collection_id'], ['collections.id'],
            name='fk_collection_access_collection_id_collections', ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name='pk_collection_access'),
        sa.UniqueConstraint(
            'collection_id', 'principal_kind', 'principal_id',
            name='uq_collection_access_principal',
        ),
    )
    op.create_index(
        'ix_collection_access_collection_id', 'collection_access', ['collection_id'],
        unique=False,
    )
    op.create_index(
        'ix_collection_access_principal_id', 'collection_access', ['principal_id'],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index('ix_collection_access_principal_id', table_name='collection_access')
    op.drop_index('ix_collection_access_collection_id', table_name='collection_access')
    op.drop_table('collection_access')
