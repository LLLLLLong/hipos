"""feat_usage_token_usage_conversation_id_system_budget

会话级成本预算：
- token_usage.conversation_id（裸 UUID 可空，会话成本归属）
- system_config.chat_budget_per_session（预算上限，None/0=关）

Revision ID: e6dab871eb13
Revises: bf2d2c29d2d4
Create Date: 2026-09-04 12:44:48.428095
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'e6dab871eb13'
down_revision: str | None = 'bf2d2c29d2d4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 仅会话成本两列 + 会话归属索引（autogenerate 混入的无关模型漂移已手工剔除）
    op.add_column('system_config', sa.Column('chat_budget_per_session', sa.Float(), nullable=True))
    op.add_column('token_usage', sa.Column('conversation_id', sa.UUID(), nullable=True))
    op.create_index(
        op.f('ix_token_usage_conversation_id'),
        'token_usage', ['conversation_id'], unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f('ix_token_usage_conversation_id'), table_name='token_usage')
    op.drop_column('token_usage', 'conversation_id')
    op.drop_column('system_config', 'chat_budget_per_session')
