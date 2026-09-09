"""feat(usage): token_usage reasoning_tokens 列

Revision ID: 11dd5f112c75
Revises: 3e23c306bb43
Create Date: 2026-09-04 05:39:01.961709
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '11dd5f112c75'
down_revision: Union[str, None] = '3e23c306bb43'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 推理 tokens 单列（usage 出口）：仅 OpenAI o1/o3/o4 系精确取，DeepSeek 留空。
    op.add_column('token_usage', sa.Column('reasoning_tokens', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('token_usage', 'reasoning_tokens')
