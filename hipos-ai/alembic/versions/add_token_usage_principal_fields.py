"""token_usage 加调用凭证主体列

Revision ID: e45d00f4bd9f
Revises: a1b2w7000001
Create Date: 2026-09-05 22:37:58.524247

嵌入方用量归属：principal_kind("api_key"|"agent_sa") + principal_id(裸 UUID 无 FK)，
None=站内 JWT/后台调用。autogenerate 噪音（uq_xxx 约束表示法差异、skills/messages
遗留）已手工剔除，本迁移仅含 token_usage 两列 + principal_id 索引。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e45d00f4bd9f'
down_revision: Union[str, None] = 'a1b2w7000001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('token_usage', sa.Column('principal_kind', sa.String(length=16), nullable=True))
    op.add_column('token_usage', sa.Column('principal_id', sa.UUID(), nullable=True))
    op.create_index(op.f('ix_token_usage_principal_id'), 'token_usage', ['principal_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_token_usage_principal_id'), table_name='token_usage')
    op.drop_column('token_usage', 'principal_id')
    op.drop_column('token_usage', 'principal_kind')
