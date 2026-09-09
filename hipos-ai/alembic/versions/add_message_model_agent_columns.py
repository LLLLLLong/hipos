"""feat_quality_message_model_agent_columns

质量归属：messages 加生成模型名 / 产出通道两可空列，仅 assistant 消息落值。
存量 assistant 消息不可追溯 → 列空保持 NULL（禁止编造回填值）。

Revision ID: 399b6519ef94
Revises: 7a1f9c3e2b40
Create Date: 2026-09-04 22:29:18.042789
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '399b6519ef94'
down_revision: str | None = '7a1f9c3e2b40'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """加两可空归属列（不加索引：聚合按 group_by 全扫，量级小无需索引）。"""
    op.add_column('messages', sa.Column('model', sa.String(length=64), nullable=True))
    op.add_column('messages', sa.Column('agent', sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column('messages', 'agent')
    op.drop_column('messages', 'model')
