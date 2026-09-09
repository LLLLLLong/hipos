"""Token 消耗统计模型 —— 每次 LLM 调用一条记录，支持按日/用户/模型聚合。"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base

# 内置价表（$/百万 token）—— 双重职责：
# ① gateway_config.model_pricing 的唯一 seed 源（唯一管理面价源 = DB model_pricing）；
# ② 记账缺省回落（DB 无该模型价时兜底）。键 input/output 与 DB model_pricing 对齐。
BUILTIN_PRICING: dict[str, dict[str, float]] = {
    "deepseek-v4-flash": {"input": 0.28, "output": 0.42},        # V4 参考价，官网为准 /models 可改
    "deepseek-v4-pro": {"input": 0.55, "output": 2.19},  # 沿 R1 占位参考价，未核实 /models 可改
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},  # 对应 seed 展示串 $3/$15
}


class TokenUsage(Base):
    """每次 LLM 调用的 Token 消耗记录。"""

    __tablename__ = "token_usage"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    model: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    endpoint: Mapped[str] = mapped_column(String(128), nullable=False)  # /chat /agent/run 等
    # 会话预算归属：裸 UUID 无 FK（conversations 删除时 usage 行仍保留供统计），
    # 仅会话级 chat/agent 调用有值；workflow/后台/直连 agent 无会话为 None（不归属会话）
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True,
    )
    # workflow 独立用量归属：裸 UUID 无 FK（workflow_executions 删除时 usage 行保留），
    # 仅带 workflow_execution_id 的工作流 run（manual/webhook/定时/客服）有值；agent-monitor
    # flow、chat/agent 调用无执行日志为 None（按 endpoint/会话各自归属）
    workflow_execution_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True,
    )
    # 嵌入方用量主体归属：principal_kind="api_key"|"agent_sa" 标识触发凭证，
    # principal_id 为凭证 UUID（裸无 FK——api_keys/service_accounts 删除时 usage 行保留，
    # 统计表语义同 conversation_id）；None=站内 JWT/后台调用（无凭证主体）。
    principal_kind: Mapped[str | None] = mapped_column(String(16), nullable=True)
    principal_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True,
    )
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int | None] = mapped_column(Integer, default=0)
    # 推理 tokens（出口单列）：仅 OpenAI o1/o3/o4 系 completion_tokens_details 精确取，
    # DeepSeek 无单列留空；不按 reasoning_content 文本估算。
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer, default=0)
    cache_hit: Mapped[int | None] = mapped_column(Integer, default=0)    # 缓存命中的 prompt tokens
    duration_ms: Mapped[int | None] = mapped_column(Integer, default=0)  # 调用耗时
    # 可靠性维度：success/error/null（null=历史成功行，聚合按 success 计）
    finish_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # 错误分类（稳定小集合：timeout/rate_limit/network/provider_error/circuit_open/other）
    error_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cost_estimate: Mapped[float | None] = mapped_column(Float, default=0.0)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), index=True
    )

    user = relationship("User")

    @classmethod
    def estimate_cost(
        cls,
        model: str,
        prompt: int,
        completion: int,
        pricing: dict[str, dict[str, float]] | None = None,
    ) -> float:
        """估算单次调用成本（美元）—— 价源：DB model_pricing 优先 → 内置回落 → 双 miss 记 0。

        Args:
            model: 模型名（与 model_configs.model_id / token_usage.model 同键）。
            prompt: 输入 token 数。
            completion: 输出 token 数。
            pricing: DB gateway_config.model_pricing（调用方从库读入后传入）；
                None/缺该模型价时回落内置 BUILTIN_PRICING。

        Returns:
            成本（美元，round 6）。DB 与内置皆无该模型价时记 0.0，不再按
            deepseek-chat 假价兜底。键兼容 input/output、prompt/completion。
        """
        prices = (pricing or {}).get(model) or BUILTIN_PRICING.get(model)
        if not prices:
            return 0.0
        prompt_cost = (prompt / 1_000_000) * prices.get("input", prices.get("prompt", 0))
        comp_cost = (completion / 1_000_000) * prices.get("output", prices.get("completion", 0))
        return round(prompt_cost + comp_cost, 6)
