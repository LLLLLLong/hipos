"""技能 when_to_use 适用场景字段

Revision ID: 4341184d9ee3
Revises: e45d00f4bd9f
Create Date: 2026-09-06 08:42:50.432342

为 skills 表新增 when_to_use 适用场景字段（激活注入时进 system prompt 供模型自决）。
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '4341184d9ee3'
down_revision: str | None = 'e45d00f4bd9f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 仅本次 D10 所需；autogenerate 混入的无关 schema 漂移（约束/索引重建、entry_point
    # 删除等）系本地 DB 落后于 HEAD 模型所致，一律剔除，不触碰非本任务表。
    op.add_column('skills', sa.Column('when_to_use', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('skills', 'when_to_use')
