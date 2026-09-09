"""add_file_path_to_documents + cleanup removed ORM columns

Revision ID: e4db9dcecbc3
Revises: 68180aa13629
Create Date: 2026-08-06 12:04:53.018189
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'e4db9dcecbc3'
down_revision: str | None = '68180aa13629'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # documents 加 file_path 列；并清理已从 ORM 移除的 model_used/token_count/request_id 列
    with op.batch_alter_table('documents') as batch_op:
        batch_op.add_column(sa.Column('file_path', sa.String(512), nullable=True))

    # conversations：删掉已从 ORM 移除的 model_used 列
    with op.batch_alter_table('conversations') as batch_op:
        try:
            batch_op.drop_column('model_used')
        except Exception:
            pass

    # messages：删掉已从 ORM 移除的 token_count、request_id 列
    with op.batch_alter_table('messages') as batch_op:
        try:
            batch_op.drop_column('token_count')
        except Exception:
            pass
        try:
            batch_op.drop_column('request_id')
        except Exception:
            pass


def downgrade() -> None:
    with op.batch_alter_table('messages') as batch_op:
        batch_op.add_column(sa.Column('request_id', sa.UUID(), nullable=True))
        batch_op.add_column(sa.Column('token_count', sa.Integer(), nullable=True))
    with op.batch_alter_table('conversations') as batch_op:
        batch_op.add_column(sa.Column('model_used', sa.String(64), nullable=True))
    with op.batch_alter_table('documents') as batch_op:
        batch_op.drop_column('file_path')
