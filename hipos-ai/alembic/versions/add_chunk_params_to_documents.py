"""add chunk params to documents

Revision ID: ccca45461fb4
Revises: c6a71a37353e
Create Date: 2026-08-18 02:49:20.425476
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'ccca45461fb4'
down_revision: Union[str, None] = 'c6a71a37353e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 文档级切块参数（已有行默认 512/64）。仅此两列，autogenerate 的
    # UUID 反射误报（NUMERIC→UUID）与 skills 漂移已剔除。
    op.add_column('documents', sa.Column('chunk_size', sa.Integer(), server_default='512', nullable=True))
    op.add_column('documents', sa.Column('chunk_overlap', sa.Integer(), server_default='64', nullable=True))


def downgrade() -> None:
    op.drop_column('documents', 'chunk_overlap')
    op.drop_column('documents', 'chunk_size')
