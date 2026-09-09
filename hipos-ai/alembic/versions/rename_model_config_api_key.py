"""rename model_configs.api_key_encrypted to api_key

Revision ID: 68ac88437924
Revises: c4d5e6f7a8b9
Create Date: 2026-08-20 23:26:04.286867
"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '68ac88437924'
down_revision: Union[str, None] = 'c4d5e6f7a8b9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """将 api_key_encrypted 重命名为 api_key（实为明文存储，旧列名有误导）。"""
    op.add_column('model_configs', sa.Column('api_key', sa.String(length=512), nullable=True))
    op.execute("UPDATE model_configs SET api_key = api_key_encrypted WHERE api_key_encrypted IS NOT NULL")
    op.drop_column('model_configs', 'api_key_encrypted')


def downgrade() -> None:
    """回滚：恢复旧列名（含数据搬迁）。"""
    op.add_column('model_configs', sa.Column('api_key_encrypted', sa.String(length=512), nullable=True))
    op.execute("UPDATE model_configs SET api_key_encrypted = api_key WHERE api_key IS NOT NULL")
    op.drop_column('model_configs', 'api_key')
