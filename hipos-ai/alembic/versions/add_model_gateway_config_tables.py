"""add_model_config_and_gateway_config

Revision ID: 951c6305a89f
Revises: 3a1b2c3d4e5f
Create Date: 2026-08-06 11:11:21.827537
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '951c6305a89f'
down_revision: str | None = '3a1b2c3d4e5f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 建 gateway_config（模型网关配置）与 model_configs（模型配置）表
    op.create_table('gateway_config',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('smart_route', sa.Boolean(), nullable=True),
        sa.Column('failover', sa.Boolean(), nullable=True),
        sa.Column('route_rules', sa.JSON(), nullable=True),
        sa.Column('fallback_chain', sa.JSON(), nullable=True),
        sa.Column('model_pricing', sa.JSON(), nullable=True),
        sa.Column('latency_threshold_ms', sa.Integer(), nullable=True),
        sa.Column('experiment', sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_gateway_config'))
    )
    op.create_table('model_configs',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('model_id', sa.String(length=128), nullable=False),
        sa.Column('name', sa.String(length=128), nullable=False),
        sa.Column('provider', sa.String(length=64), nullable=False),
        sa.Column('is_builtin', sa.Boolean(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('api_base_url', sa.String(length=512), nullable=True),
        sa.Column('api_key_encrypted', sa.String(length=512), nullable=True),
        sa.Column('context_window', sa.Integer(), nullable=True),
        sa.Column('pricing', sa.String(length=128), nullable=True),
        sa.Column('priority', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_model_configs'))
    )
    op.create_index(op.f('ix_model_configs_model_id'), 'model_configs', ['model_id'], unique=True)


def downgrade() -> None:
    op.drop_index(op.f('ix_model_configs_model_id'), table_name='model_configs')
    op.drop_table('model_configs')
    op.drop_table('gateway_config')
