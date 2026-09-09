"""增强模型网关 —— Exponential Backoff 重试 + 降级链 + 熔断。

三层容错机制：
    1. 重试：单模型失败时，指数退避重试（max_retries=3, base_delay=1s）
    2. 降级链：单个模型重试耗尽后，按 fallback_chain 配置切换到备选模型
    3. 熔断：连续失败 >= CIRCUIT_THRESHOLD(5) 次后，打开熔断器
            冷却 CIRCUIT_COOLDOWN(30s) 后自动尝试恢复

熔断状态为模块级变量，跨 EnhancedGateway 实例（每请求新建）累积，
避免熔断因实例生命周期而失效。
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.gateway.llm import LLMGateway, get_gateway
from src.infra.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

# ── 熔断阈值（模块级状态：跨请求共享，进程内累积）──
CIRCUIT_THRESHOLD = 5      # 连续失败次数，超过即熔断
CIRCUIT_COOLDOWN = 30       # 熔断冷却时间（秒）

_circuit_failures = 0       # 当前连续失败计数
_circuit_open = False       # 熔断器是否打开
_circuit_reset_at = 0.0     # 熔断器打开的冷却截止时间戳


def _is_transient(exc: Exception) -> bool:
    """判断异常是否为瞬时故障（可重试）。

    瞬时：网络超时/连接错误、HTTP 429/500/502/503/504。
    非瞬时：ValueError、4xx（除 429）等配置/参数错误 → 直接抛出，不重试不进熔断。
    """
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, ConnectionError)):
        return True
    # openai SDK / httpx 的 HTTPStatusError 都带 status_code 或 response.status_code
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is not None:
        return status in (429, 500, 502, 503, 504)
    # openai SDK 的超时/连接错误（类型名匹配，避免硬依赖 openai 模块）
    return type(exc).__name__ in ("APITimeoutError", "APIConnectionError")


class CircuitOpenError(RuntimeError):
    """熔断器打开（服务暂时不可用）—— 失败分类为 circuit_open，与普通 RuntimeError 区分。"""


# ── 失败分类：稳定小集合（与 token_tracker.ERROR_TYPES 对齐，勿各自扩展）──
ERROR_TIMEOUT = "timeout"
ERROR_RATE_LIMIT = "rate_limit"
ERROR_NETWORK = "network"
ERROR_PROVIDER = "provider_error"
ERROR_CIRCUIT = "circuit_open"
ERROR_OTHER = "other"


def _classify_error(exc: Exception) -> str:
    """把网关实际异常分支映射为稳定 error_type。

    顺序：特定子类先判 → HTTP status 兜底 → other。
    """
    if isinstance(exc, CircuitOpenError):
        return ERROR_CIRCUIT
    if isinstance(exc, httpx.TimeoutException) or type(exc).__name__ == "APITimeoutError":
        return ERROR_TIMEOUT
    if isinstance(exc, (httpx.ConnectError, ConnectionError)) or type(
        exc
    ).__name__ == "APIConnectionError":
        return ERROR_NETWORK
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is not None:
        # 429 限流单独分类；其余（含 4xx 配置/5xx 服务端）归 provider_error
        return ERROR_RATE_LIMIT if status == 429 else ERROR_PROVIDER
    return ERROR_OTHER


class EnhancedGateway:
    """带容错的 LLM 网关包装器。

    在 LLMGateway 基础上增加三层容错：
    - 指数退避重试（max_retries 次，每次 delay = base_delay * 2^attempt）
    - 降级链（从 model → fallback_chain 依次尝试）
    - 熔断器（模块级状态，跨请求累积：连续失败超阈值 → 拒绝请求 → 冷却后恢复）

    用法：
        gateway = EnhancedGateway(db=db_session)
        result = await gateway.generate(messages=[...], model="gpt-4o-mini")
    """

    max_retries: int = 3
    base_delay: float = 1.0

    def __init__(
        self,
        db: AsyncSession | None = None,
        *,
        endpoint: str = "",
        user_id: Any | None = None,
        ip_address: str | None = None,
        conversation_id: Any | None = None,
        workflow_execution_id: Any | None = None,
    ):
        """初始化增强网关。

        Args:
            db: 数据库会话，用于从 gateway_config 表读取降级链和熔断配置，
                同时是 usage 出口记账的写库会话。传 None 则禁用降级链（仅使用
                重试机制）且不记账。
            endpoint: usage 记账的来源标记（如 /chat、/agent/run/{id}）。空串=
                不记账（向后兼容默认）。
            user_id: usage 记账归属用户（可空，dashboard 按用户过滤用）。
            ip_address: usage 记账来源 IP。
            conversation_id: 会话级成本归属——仅会话级 chat/agent 路径传入；
                默认 None 不影响既有 endpoint 记账语义（workflow/后台不归属会话）。
            workflow_execution_id: 工作流执行成本归属——execute_workflow 带
                execution_id 运行时节点网关传入，默认 None（非 workflow run 不归属）。
        """
        self.inner: LLMGateway | None = None
        self._db = db
        self.endpoint = endpoint
        self.user_id = user_id
        self.ip_address = ip_address
        self.conversation_id = conversation_id
        self.workflow_execution_id = workflow_execution_id

    # ── 降级链 ─────────────────────────────────

    async def _fallback_chain(self, model: str) -> list[str]:
        """从 gateway_config.fallback_chain 构建降级尝试序列。

        Args:
            model: 主模型名称。

        Returns:
            list[str]: 按优先级排序的模型名列表，如 ["gpt-4o", "gpt-4o-mini"]。
                       如果无配置或无 DB，返回仅含当前模型的单元素列表。
        """
        chain = [model] if model else []
        if not self._db:
            return chain

        # 从 DB 加载降级链配置
        from src.crud.model_config_repository import (
            ModelConfigRepository,
        )
        try:
            repo = ModelConfigRepository(self._db)
            cfg = await repo.get_gateway_config()
            if not cfg.failover:
                return [model]  # 降级开关关闭 → 仅主模型
            # 沿降级链遍历，直到末尾或循环
            cur = model
            while cur and cur in (cfg.fallback_chain or {}):
                nxt = cfg.fallback_chain[cur]
                if nxt and nxt not in chain:
                    chain.append(nxt)
                cur = nxt
        except Exception:
            logger.warning("降级链加载失败", exc_info=True)
        return chain

    def _get_inner(self) -> LLMGateway:
        """获取内层 LLMGateway 单例。

        Returns:
            LLMGateway: 延迟初始化的网关实例。
        """
        if self.inner is None:
            self.inner = get_gateway()
        return self.inner

    # ── 公开接口 ─────────────────────────────────

    async def generate(self, messages: list[dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
        """一次性生成回复（带容错 + 出口 usage 记账）。

        Args:
            messages: 对话消息列表。
            **kwargs: 传递给 LLMGateway.generate，关键 kwarg 为 model。

        Returns:
            dict: 统一格式的回复，{role, content, usage}。
        """
        started = time.monotonic()
        try:
            result = await self._try(
                lambda **kw: self._get_inner().generate(messages=messages, db=self._db, **kw),
                **kwargs,
            )
        except Exception as exc:
            # 失败出口落 error 行（重试/降级/熔断全部耗尽才到此）
            await self._log_failure(kwargs.get("model") or "", exc, started)
            raise
        await self._account(
            kwargs.get("model") or "",
            result.get("usage"),
            messages,
            str(result.get("content") or ""),
            int((time.monotonic() - started) * 1000),
        )
        return result

    async def stream(
        self, messages: list[dict[str, Any]], **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        """流式生成回复（带容错 + 出口 usage 记账）。

        Args:
            messages: 对话消息列表。
            **kwargs: 传递给 LLMGateway.stream。

        Yields:
            dict: 流式 chunk。
        """
        if self._db is None or not self.endpoint:
            # 未启用出口记账 → 完全透传（保持既有调用方行为）
            async for chunk in self._try_stream(
                lambda **kw: self._get_inner().stream(
                    messages=messages, db=self._db, **kw
                ),
                **kwargs,
            ):
                yield chunk
            return
        async for chunk in self._stream_accounted(messages, kwargs):
            yield chunk

    async def _stream_accounted(
        self, messages: list[dict[str, Any]], kwargs: dict[str, Any]
    ) -> AsyncIterator[dict[str, Any]]:
        """流式出口记账版本：透传每个 chunk，流正常结束后统一写 usage。

        done chunk 缺 usage（供应商未返回）时按消息/输出字符兜底估算；
        流中途异常/被取消 → 起记一条 error 行（已发内容不回滚，故该行
        不记 token——避免与"已收字节点数"重复估算，只承载失败维度）。
        """
        started = time.monotonic()
        full: list[str] = []
        usage: dict[str, Any] | None = None
        try:
            async for chunk in self._try_stream(
                lambda **kw: self._get_inner().stream(
                    messages=messages, db=self._db, **kw
                ),
                **kwargs,
            ):
                if chunk.get("type") == "content":
                    delta = chunk.get("delta") or ""
                    if delta:
                        full.append(delta)
                elif chunk.get("type") == "done":
                    usage = chunk.get("usage") or usage
                yield chunk
        except Exception as exc:
            await self._log_failure(kwargs.get("model") or "", exc, started)
            raise
        else:
            await self._account(
                kwargs.get("model") or "",
                usage,
                messages,
                "".join(full),
                int((time.monotonic() - started) * 1000),
            )

    async def _account(
        self,
        model: str,
        usage: dict[str, Any] | None,
        messages: list[dict[str, Any]],
        content: str,
        duration_ms: int,
    ) -> None:
        """网关 generate/stream 成功出口统一写 token_usage（单点收口）。

        仅当构造时传了 db 且 endpoint 非空时记账；usage 缺失按字符兜底估算。
        log_usage 默认 finish_status=success；记账失败只告警，绝不影响响应。
        """
        if self._db is None or not self.endpoint or not model:
            return
        from src.core.token_tracker import estimate_tokens, log_usage

        if usage:
            prompt = int(usage.get("prompt_tokens") or 0)
            completion = int(usage.get("completion_tokens") or 0)
            total = int(usage.get("total_tokens") or 0)
            reasoning = usage.get("reasoning_tokens")
        else:
            est = estimate_tokens(messages, content)
            prompt = est["prompt_tokens"]
            completion = est["completion_tokens"]
            total = prompt + completion
            reasoning = None
        try:
            await log_usage(
                self._db,
                user_id=self.user_id,
                model=model,
                endpoint=self.endpoint,
                conversation_id=self.conversation_id,
                workflow_execution_id=self.workflow_execution_id,
                prompt_tokens=prompt,
                completion_tokens=completion,
                total_tokens=total or (prompt + completion),
                reasoning_tokens=reasoning,
                duration_ms=duration_ms,
                ip_address=self.ip_address,
            )
        except Exception:
            logger.warning(
                "usage 记账失败，不影响模型响应 endpoint=%s model=%s",
                self.endpoint, model, exc_info=True,
            )

    async def _log_failure(
        self,
        model: str,
        exc: Exception,
        started: float,
    ) -> None:
        """失败出口：重试/降级/熔断耗尽时落一条 finish_status=error 行。

        失败行只承载失败维度（调用计数 + error_type + duration_ms），token 记 0——
        不污染 token/成本统计（token 仪表只计成功行），记账失败只告警。
        """
        if self._db is None or not self.endpoint or not model:
            return
        from src.core.token_tracker import log_usage

        etype = _classify_error(exc)
        try:
            await log_usage(
                self._db,
                user_id=self.user_id,
                model=model,
                endpoint=self.endpoint,
                conversation_id=self.conversation_id,
                workflow_execution_id=self.workflow_execution_id,
                finish_status="error",
                error_type=etype,
                duration_ms=int((time.monotonic() - started) * 1000),
                ip_address=self.ip_address,
            )
        except Exception:
            logger.warning(
                "失败记账写入异常，不影响模型响应 endpoint=%s model=%s type=%s",
                self.endpoint, model, etype, exc_info=True,
            )

    # ── 重试 + 降级核心 ─────────────────────────

    async def _try(
        self, fn: Callable[..., Awaitable[dict[str, Any]]], **kwargs: Any
    ) -> dict[str, Any]:
        """执行 generate 调用，带重试和降级。

        流程：
          for 每个降级模型:
              for 重试 0..max_retries:
                  尝试 fn() → 成功则熔断归零 + 返回
                  失败 → _fail() + 指数退避
              重试耗尽 → 切换到下一个降级模型

        Args:
            fn: 异步可调用对象，kwd 参数为 model 等。
            **kwargs: 包含 model 等参数。

        Returns:
            dict: 统一格式的回复。

        Raises:
            RuntimeError: 所有模型（含降级链）均失败。
        """
        self._check()

        models = await self._fallback_chain(kwargs.get("model", ""))
        last = None

        # 外层：遍历降级链
        for i, m in enumerate(models):
            kwargs["model"] = m
            # 内层：指数退避重试
            for attempt in range(self.max_retries + 1):
                try:
                    result = await fn(**kwargs)
                    self._ok()          # 成功 → 重置熔断计数
                    return result
                except Exception as e:
                    # 非瞬时错误（配置/参数问题）→ 直接抛出，不重试不进熔断
                    if not _is_transient(e):
                        raise
                    last = e
                    self._fail()        # 失败 → 累加熔断计数
                    # 重试耗尽且还有降级模型 → break 到下一个模型
                    if attempt == self.max_retries and i < len(models) - 1:
                        break
                    # 还有重试次数 → 指数退避等待
                    if attempt < self.max_retries:
                        await asyncio.sleep(
                            self.base_delay * (2 ** attempt)
                        )

        raise last or RuntimeError("所有模型均已尝试，调用失败")

    async def _try_stream(self, fn: Any, **kwargs: Any) -> AsyncIterator[dict[str, Any]]:
        """执行 stream 调用，带重试和降级。

        与 _try 流程相同，但处理的是异步迭代器。
        在最后一个 model/attempt 不捕获异常，直接向上抛出让调用方感知。

        Args:
            fn: 异步可调用对象，返回 AsyncIterator[dict]。
            **kwargs: 包含 model 等参数。

        Yields:
            dict: 流式 chunk。
        """
        self._check()

        models = await self._fallback_chain(kwargs.get("model", ""))
        last = None
        emitted = False  # 是否已向外 yield 过 chunk（已发内容不可回滚）

        # 外层：遍历降级链
        for i, m in enumerate(models):
            kwargs["model"] = m
            # 内层：指数退避重试
            for attempt in range(self.max_retries + 1):
                if attempt > 0:
                    # 指数退避等待
                    await asyncio.sleep(
                        self.base_delay * (2 ** (attempt - 1))
                    )
                try:
                    async for chunk in fn(**kwargs):
                        emitted = True
                        yield chunk
                    self._ok()          # 成功 → 重置熔断计数
                    return
                except Exception as e:
                    # 已发出内容：重试/降级会导致重复输出 → 直接抛出，让调用方发错误事件
                    if emitted:
                        raise
                    # 非瞬时错误（配置/参数问题）→ 直接抛出，不重试不进熔断
                    if not _is_transient(e):
                        raise
                    last = e
                    self._fail()        # 失败 → 累加熔断计数
                    # 重试耗尽且还有降级模型 → break 到下一个
                    if attempt == self.max_retries and i < len(models) - 1:
                        break

        raise last or RuntimeError(
            "流式调用失败，所有降级模型均已尝试"
        )

    # ── 熔断器 ──────────────────────────────────

    def _check(self) -> None:
        """熔断检查：如果熔断器打开且未到冷却时间，直接拒绝请求。

        状态为模块级（跨请求累积）。冷却时间到自动恢复。

        Raises:
            RuntimeError: 熔断器已打开，服务暂时不可用。
        """
        global _circuit_open, _circuit_failures, _circuit_reset_at
        if _circuit_open:
            if time.time() > _circuit_reset_at:
                # 冷却时间到 → 自动恢复
                _circuit_open = False
                _circuit_failures = 0
            else:
                raise CircuitOpenError("服务暂时不可用，请稍后再试")

    def _ok(self) -> None:
        """成功回调：将熔断失败计数归零。"""
        global _circuit_failures
        _circuit_failures = 0

    def _fail(self) -> None:
        """失败回调：累加失败计数，达到阈值则打开熔断器。"""
        global _circuit_failures, _circuit_open, _circuit_reset_at
        _circuit_failures += 1
        if _circuit_failures >= CIRCUIT_THRESHOLD:
            _circuit_open = True
            _circuit_reset_at = time.time() + CIRCUIT_COOLDOWN


def make_llm_call(
    *,
    endpoint: str,
    user_id: Any | None = None,
    conversation_id: Any | None = None,
) -> Callable[..., Awaitable[dict[str, Any]]]:
    """构造注入 ReActAgent 的 llm_call —— 每次 LLM 调用独立会话 + EnhancedGateway。

    供 supervisor / agent_api / agent_monitor 等无请求会话上下文的 agent 域使用：
    每次调用开新 AsyncSession + EnhancedGateway（自带重试/降级/熔断/DB 自定义模型），
    出口统一写 token_usage；run_agent_chat / workflow 等已持有会话的调用方直接
    建 gateway 注入即可，无需本工厂。
    conversation_id（可选）：会话级成本归属；默认 None 不归属会话（不参与预算）。
    """
    async def _call(messages: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
        async with AsyncSessionLocal() as db:
            gateway = EnhancedGateway(
                db=db, endpoint=endpoint, user_id=user_id,
                conversation_id=conversation_id,
            )
            result = await gateway.generate(messages=messages, **kw)
            await db.commit()
            return result

    return _call
