"""add connector_actions table and connector_calls action columns

动作层最小版：新增 connector_actions 表（业务动作目录）；
connector_calls 补 action_id/action_code 两可空列（动作调用溯源，删除后置 NULL）。
手裁自 autogenerate（其余为预存唯一约束/索引表示漂移噪音，非本次改动）。

Revision ID: 2956c48ace5d
Revises: 399b6519ef94
Create Date: 2026-09-04 23:13:15.036554
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '2956c48ace5d'
down_revision: str | None = '399b6519ef94'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """建动作目录表 + connector_calls 补动作溯源两列。"""
    op.create_table(
        'connector_actions',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('connector_id', sa.UUID(), nullable=False),
        sa.Column('code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=64), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('method', sa.String(length=8), nullable=True),
        sa.Column('path', sa.String(length=512), nullable=True),
        sa.Column('params_schema', sa.JSON(), nullable=True),
        sa.Column('danger', sa.String(length=16), nullable=True),
        sa.Column('idempotent', sa.Boolean(), nullable=True),
        sa.Column('output_fields', sa.JSON(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
        sa.CheckConstraint(
            "danger IN ('read', 'write', 'destructive')",
            name=op.f('ck_connector_actions_danger'),
        ),
        sa.ForeignKeyConstraint(
            ['connector_id'], ['connectors.id'],
            name=op.f('fk_connector_actions_connector_id_connectors'),
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_connector_actions')),
    )
    op.create_index(op.f('ix_connector_actions_code'), 'connector_actions', ['code'], unique=True)
    op.create_index(
        op.f('ix_connector_actions_connector_id'), 'connector_actions',
        ['connector_id'], unique=False,
    )
    op.create_index(
        op.f('ix_connector_actions_created_at'), 'connector_actions',
        ['created_at'], unique=False,
    )

    op.add_column('connector_calls', sa.Column('action_id', sa.UUID(), nullable=True))
    op.add_column('connector_calls', sa.Column('action_code', sa.String(length=64), nullable=True))
    op.create_index(
        op.f('ix_connector_calls_action_id'), 'connector_calls', ['action_id'], unique=False
    )
    op.create_foreign_key(
        op.f('fk_connector_calls_action_id_connector_actions'),
        'connector_calls', 'connector_actions', ['action_id'], ['id'],
        ondelete='SET NULL',
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f('fk_connector_calls_action_id_connector_actions'),
        'connector_calls', type_='foreignkey',
    )
    op.drop_index(op.f('ix_connector_calls_action_id'), table_name='connector_calls')
    op.drop_column('connector_calls', 'action_code')
    op.drop_column('connector_calls', 'action_id')
    op.drop_index(op.f('ix_connector_actions_created_at'), table_name='connector_actions')
    op.drop_index(op.f('ix_connector_actions_connector_id'), table_name='connector_actions')
    op.drop_index(op.f('ix_connector_actions_code'), table_name='connector_actions')
    op.drop_table('connector_actions')
