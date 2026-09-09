"""feat_usage_workflow_execution_attribution

workflow 独立用量记账：
- token_usage.workflow_execution_id（裸 UUID 可空，flow LLM/agent 节点用量归属单次执行）
- workflow_executions.total_tokens / cost_estimate（运行结束写回聚合成本）

Revision ID: 329983ef0c96
Revises: d4c069c80c7e
Create Date: 2026-09-04 15:20:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '329983ef0c96'
down_revision: str | None = 'd4c069c80c7e'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 仅本次新增列 + 归属索引（autogenerate 混入的无关模型漂移已手工剔除）
    op.add_column('token_usage', sa.Column('workflow_execution_id', sa.UUID(), nullable=True))
    op.create_index(
        op.f('ix_token_usage_workflow_execution_id'),
        'token_usage', ['workflow_execution_id'], unique=False,
    )
    op.add_column(
        'workflow_executions',
        sa.Column('total_tokens', sa.Integer(), nullable=True, server_default=sa.text('0')),
    )
    op.add_column(
        'workflow_executions',
        sa.Column('cost_estimate', sa.Float(), nullable=True, server_default=sa.text('0.0')),
    )


def downgrade() -> None:
    op.drop_column('workflow_executions', 'cost_estimate')
    op.drop_column('workflow_executions', 'total_tokens')
    op.drop_index(op.f('ix_token_usage_workflow_execution_id'), table_name='token_usage')
    op.drop_column('token_usage', 'workflow_execution_id')
