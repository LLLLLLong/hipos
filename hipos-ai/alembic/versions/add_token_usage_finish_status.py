"""feat_usage_token_usage_reliability

token_usage 补 finish_status / error_type 列（调用级失败维度）。

Revision ID: bf2d2c29d2d4
Revises: 11dd5f112c75
Create Date: 2026-09-04 12:20:19.964847
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'bf2d2c29d2d4'
down_revision: Union[str, None] = '11dd5f112c75'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 可靠性维度：仅新增两列（autogenerate 混入的无关模型漂移已手工剔除）
    op.add_column('token_usage', sa.Column('finish_status', sa.String(length=16), nullable=True))
    op.add_column('token_usage', sa.Column('error_type', sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column('token_usage', 'error_type')
    op.drop_column('token_usage', 'finish_status')
