"""add_system_config

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-08-06 14:30:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'c3d4e5f6a7b8'
down_revision: str | None = 'b2c3d4e5f6a7'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 建 system_config 系统设置表
    op.create_table('system_config',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('app_name', sa.String(128), nullable=True),
        sa.Column('default_model', sa.String(128), nullable=True),
        sa.Column('max_context_length', sa.Integer(), nullable=True),
        sa.Column('stream_enabled', sa.Boolean(), nullable=True),
        sa.Column('temperature', sa.Float(), nullable=True),
        sa.Column('rate_limit_per_min', sa.Integer(), nullable=True),
        sa.Column('guard_injection', sa.Boolean(), nullable=True),
        sa.Column('guard_mask', sa.Boolean(), nullable=True),
        sa.Column('audit_enabled', sa.Boolean(), nullable=True),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_system_config'))
    )


def downgrade() -> None:
    op.drop_table('system_config')
