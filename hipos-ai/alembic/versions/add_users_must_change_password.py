"""add must_change_password user 交付强制首登改密

Revision ID: 90617b7ff013
Revises: 1fa36b5e6099481b
Create Date: 2026-09-07 02:10:48.509899
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '90617b7ff013'
down_revision: Union[str, None] = '1fa36b5e6099481b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 交付强制首登改密：存量行默认 false，仅新 seed（默认口令建档）置 true
    op.add_column('users', sa.Column(
        'must_change_password', sa.Boolean(),
        server_default=sa.text('false'), nullable=False,
    ))


def downgrade() -> None:
    op.drop_column('users', 'must_change_password')
