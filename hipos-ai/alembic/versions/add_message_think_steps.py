"""add message think/steps

Revision ID: b69bebd436d7
Revises: c86e6ac427d6
Create Date: 2026-08-31 13:49:00.676847
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'b69bebd436d7'
down_revision: Union[str, None] = 'c86e6ac427d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # messages 表新增思考过程文本与工具轨迹步骤（agent 模式持久化用）
    op.add_column('messages', sa.Column('think_content', sa.Text(), nullable=True))
    op.add_column('messages', sa.Column('steps', postgresql.JSON(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('messages', 'steps')
    op.drop_column('messages', 'think_content')
