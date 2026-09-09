"""用量归集主体上下文 —— 认证层把调用凭证主体注入，记账出口读取落库。

能力层（gateway/embedder）记 token_usage 时无 HTTP Request 访问，经本 ContextVar
把「本次调用由哪个 api_key/SA 触发」从认证层透传到记账点。同一 async task 内
ContextVar 传播：workflow 由 HTTP handler 同协程驱动（asyncio.wait_for）可覆盖；
webhook/定时触发无认证上下文 → 缺省 None → TokenUsage.principal_kind 留空（归后台）。

FastAPI 每请求独立 task、context 随请求销毁 → 认证依赖 set 后无需手动 reset，
不会跨请求泄漏；同请求多路认证互斥（get_current_user 一次命中即返回）。
"""

from contextvars import ContextVar

# 值域与 TokenUsage.principal_kind 对齐（新增凭证类型须两端同步，勿各自扩展）
PRINCIPAL_KINDS = ("api_key", "agent_sa")

usage_principal_var: ContextVar[tuple[str, str] | None] = ContextVar(
    "usage_principal", default=None
)


def set_usage_principal(kind: str, principal_id: str) -> None:
    """注入当前调用的凭证主体。

    Args:
        kind: 凭证类型，限 PRINCIPAL_KINDS（api_key/agent_sa）。
        principal_id: 凭证 UUID 字符串（与 ApiKey.id / AgentServiceAccount.id 一致）。

    Raises:
        AssertionError: kind 不在 PRINCIPAL_KINDS 时（编程错误，早暴露）。
    """
    assert kind in PRINCIPAL_KINDS, f"未知凭证主体类型: {kind}"
    usage_principal_var.set((kind, principal_id))
