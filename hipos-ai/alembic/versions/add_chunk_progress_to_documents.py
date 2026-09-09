"""add chunk progress to documents

Revision ID: 063e9190b4b5
Revises: ccca45461fb4
Create Date: 2026-08-18 03:24:50.968055
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '063e9190b4b5'
down_revision: Union[str, None] = 'ccca45461fb4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 文档索引进度（已有行默认 0）。仅此两列，autogenerate 的 UUID 反射误报
    # （NUMERIC→UUID）与其它表漂移已剔除。
    op.add_column('documents', sa.Column('chunks_total', sa.Integer(), server_default='0', nullable=False))
    op.add_column('documents', sa.Column('chunks_indexed', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('documents', 'chunks_indexed')
    op.drop_column('documents', 'chunks_total')
