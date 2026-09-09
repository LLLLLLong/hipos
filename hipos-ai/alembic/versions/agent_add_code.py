"""agent_add_code

Revision ID: b1c2d3e4f501
Revises: a499d4d50632
Create Date: 2026-08-18 14:20:00.000000

为 agent_configs 表新增业务编号 code（必填、全局唯一）。
存量行按 agent_id 前缀回填，保证 NOT NULL 约束可用。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = 'b1c2d3e4f501'
down_revision: str | None = 'a499d4d50632'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. 加列：先 nullable，回填后再收紧 NOT NULL（PG 非空表加 NOT NULL 列须先回填）
    with op.batch_alter_table('agent_configs') as batch_op:
        batch_op.add_column(sa.Column('code', sa.String(length=64), nullable=True))

    # 2. 回填存量行：基于 agent_id 前缀生成唯一编号（AGT-{AGENT_ID 大写}）
    op.execute(
        "UPDATE agent_configs SET code = 'AGT-' || UPPER(agent_id) "
        "WHERE code IS NULL OR code = ''"
    )

    # 3. 收窄为 NOT NULL + 唯一约束 + 索引（与 agent_id 列保持一致的模式）
    with op.batch_alter_table('agent_configs') as batch_op:
        batch_op.alter_column(
            'code', existing_type=sa.String(length=64), nullable=False
        )
        batch_op.create_unique_constraint('uq_agent_configs_code', ['code'])
        batch_op.create_index('ix_agent_configs_code', ['code'], unique=False)


def downgrade() -> None:
    # batch 模式重建表，自动移除 code 列及其唯一约束/索引
    with op.batch_alter_table('agent_configs') as batch_op:
        batch_op.drop_column('code')
