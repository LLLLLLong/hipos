"""add_collections_and_document_collection

Revision ID: c6a71a37353e
Revises: f1fc913167df
Create Date: 2026-08-18 01:19:57.810534
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c6a71a37353e'
down_revision: Union[str, None] = 'f1fc913167df'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 知识库集合表
    op.create_table('collections',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('is_active', sa.Boolean(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_collections'))
    )
    op.create_index(op.f('ix_collections_name'), 'collections', ['name'], unique=True)
    # 文档归属集合（空=未分组），删除集合时置空不删文档。
    with op.batch_alter_table('documents') as batch_op:
        batch_op.add_column(sa.Column('collection_id', sa.UUID(), nullable=True))
        batch_op.create_index(op.f('ix_documents_collection_id'), ['collection_id'])
        batch_op.create_foreign_key(
            op.f('fk_documents_collection_id_collections'),
            'collections', ['collection_id'], ['id'], ondelete='SET NULL',
        )


def downgrade() -> None:
    with op.batch_alter_table('documents') as batch_op:
        batch_op.drop_constraint(op.f('fk_documents_collection_id_collections'), type_='foreignkey')
        batch_op.drop_index(op.f('ix_documents_collection_id'))
        batch_op.drop_column('collection_id')
    op.drop_index(op.f('ix_collections_name'), table_name='collections')
    op.drop_table('collections')
