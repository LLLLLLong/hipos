"""feat_workflow_execution_awaiting

awaiting 人工断点：workflow_executions 加两列
- resume_state（JSON nullable）：挂起现场 checkpoint（续跑种子）
- pending_info（JSON nullable）：awaiting 节点挂起元数据（mode/prompt/ref，供前端挂起卡片）

Revision ID: a1b2w7000001
Revises: 95ba15850d09
Create Date: 2026-09-05 00:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a1b2w7000001'
down_revision: str | None = '95ba15850d09'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 与 ORM JSON 列对齐（PG 原生 JSON 类型）
    op.add_column('workflow_executions', sa.Column('resume_state', sa.JSON(), nullable=True))
    op.add_column('workflow_executions', sa.Column('pending_info', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('workflow_executions', 'pending_info')
    op.drop_column('workflow_executions', 'resume_state')
