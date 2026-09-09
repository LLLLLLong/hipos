"""LLM 模型网关 —— 基于 openai SDK 的统一调用入口。

支持的提供商（通过 .env 配置 API Key 即自动注册）：
    DEEPSEEK_API_KEY  → deepseek-v4-flash / deepseek-v4-pro
    OPENAI_API_KEY    → gpt-4o-mini / gpt-4o / gpt-4
    ANTHROPIC_API_KEY → claude-sonnet-4-20250514

安装 LiteLLM（可选）：pip install litellm
    安装后自动支持 50+ 提供商（Google/Gemini/Qwen/GLM/Moonshot/Llama...）
"""

import json as _json
import logging
from collections.abc import AsyncIterator
from typing import Any, cast

import httpx
from openai import AsyncOpenAI, AsyncStream
from openai.types.chat import (
    ChatCompletion,
    ChatCompletionChunk,
    ChatCompletionMessageParam,
)
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings

logger = logging.getLogger(__name__)


class AnthropicClient:
    """Anthropic Messages API 客户端 —— 使用 httpx 直连（非 OpenAI 兼容）。

    用于 Claude 系列模型，直接调用 Anthropic 原生 Messages API。
    支持 generate（一次性）和 stream（SSE 流式）两种模式。
    """

    def __init__(self, api_key: str):
        """初始化 Anthropic 客户端。

        Args:
            api_key: Anthropic API Key，从 ANTHROPIC_API_KEY 环境变量获取。
        """
        self.api_key = api_key
        self.base_url = settings.anthropic_base_url
        self._http: httpx.AsyncClient | None = None

    async def _client(self) -> httpx.AsyncClient:
        """获取或创建 httpx 客户端实例（延迟初始化，复用连接）。

        Returns:
            httpx.AsyncClient: 配置了 60 秒超时的异步 HTTP 客户端。
        """
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=60)
        return self._http

    async def generate(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any
    ) -> dict[str, Any]:
        """使用 Anthropic Messages API 一次性生成回复。

        Args:
            model: 模型名称，如 'claude-sonnet-4-20250514'。
            messages: OpenAI 格式的消息列表 [{"role": "...", "content": "..."}]。
            **kwargs: 额外参数，支持 temperature、max_tokens。

        Returns:
            dict: 统一格式的回复，包含 role/content/usage 字段。
        """
        client = await self._client()

        # ── OpenAI 格式 → Anthropic 格式转换 ──
        system = ""
        anthropic_msgs = []
        for m in messages:
            if m["role"] == "system":
                system = m["content"]
            else:
                anthropic_msgs.append({"role": m["role"], "content": m["content"]})

        # ── 构建请求体 ──
        body = {
            "model": model,
            "max_tokens": kwargs.get("max_tokens", 4096),
            "messages": anthropic_msgs,
        }
        if system:
            body["system"] = system
        if kwargs.get("temperature") is not None:
            body["temperature"] = kwargs["temperature"]

        # ── 发送请求 ──
        resp = await client.post(
            f"{self.base_url}/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json=body,
        )
        resp.raise_for_status()
        data = resp.json()

        # ── Anthropic 格式 → 统一格式 ──
        return {
            "role": "assistant",
            "content": data["content"][0]["text"],
            "usage": {
                "prompt_tokens": data["usage"]["input_tokens"],
                "completion_tokens": data["usage"]["output_tokens"],
                "total_tokens": (
                    data["usage"]["input_tokens"]
                    + data["usage"]["output_tokens"]
                ),
            },
        }

    async def stream(
        self, model: str, messages: list[dict[str, Any]], **kwargs: Any
    ) -> AsyncIterator[dict[str, Any]]:
        """使用 Anthropic Messages API 流式生成回复。

        Args:
            model: 模型名称。
            messages: OpenAI 格式的消息列表。
            **kwargs: 额外参数，支持 temperature、max_tokens。

        Yields:
            dict: 流式 chunk，type 为 'content'（文本增量）/ 'done'（结束，
                  携带完整内容和 usage 信息）。
        """
        client = await self._client()

        # ── OpenAI 格式 → Anthropic 格式 ──
        system = ""
        anthropic_msgs = []
        for m in messages:
            if m["role"] == "system":
                system = m["content"]
            else:
                anthropic_msgs.append({"role": m["role"], "content": m["content"]})

        # ── 构建流式请求体 ──
        body = {
            "model": model,
            "max_tokens": kwargs.get("max_tokens", 4096),
            "messages": anthropic_msgs,
            "stream": True,
        }
        if system:
            body["system"] = system

        # ── SSE 流读取 ──
        async with client.stream(
            "POST",
            f"{self.base_url}/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            json=body,
        ) as resp:
            resp.raise_for_status()
            full = ""
            usage_info = None
            async for line in resp.aiter_lines():
                if line.startswith("data: "):
                    try:
                        data = _json.loads(line[6:])
                        # content_block_delta: 文本增量
                        if data.get("type") == "content_block_delta":
                            delta = data["delta"]["text"]
                            full += delta
                            yield {"type": "content", "delta": delta}
                        # message_delta: 流结束信号，携带 usage
                        elif data.get("type") == "message_delta":
                            usage_info = data.get("usage")
                    except Exception:
                        # 畸形/未知 SSE data 行（非 JSON）→ 跳过，不中断流
                        logger.debug("Anthropic 流式响应行解析失败，已跳过", exc_info=True)

            # ── 流结束：发送 done chunk ──
            yield {"type": "done", "content": full, "usage": usage_info}


def _usage_reasoning_tokens(usage: Any) -> int | None:
    """提取 OpenAI 系 reasoning_tokens（o1/o3/o4 的 completion_tokens_details）。

    仅精确取；DeepSeek 等无该字段的返回 None（reasoning_tokens 单列留空，不估算）。
    """
    details = getattr(usage, "completion_tokens_details", None)
    if details is None:
        return None
    rt = getattr(details, "reasoning_tokens", None)
    return rt if isinstance(rt, int) else None


def _openai_result(resp: ChatCompletion) -> dict[str, Any]:
    """将 OpenAI ChatCompletion 响应归一化为统一 {role, content, usage} 结构。"""
    result = resp.choices[0].message.model_dump(exclude_none=True)
    if resp.usage:
        usage: dict[str, Any] = {
            "prompt_tokens": resp.usage.prompt_tokens,
            "completion_tokens": resp.usage.completion_tokens,
            "total_tokens": resp.usage.total_tokens,
        }
        rt = _usage_reasoning_tokens(resp.usage)
        if rt is not None:
            usage["reasoning_tokens"] = rt
        result["usage"] = usage
    return result


async def _get_custom_cfg(db: AsyncSession, model: str) -> tuple[Any, Any] | None:
    """查询 DB 自定义模型配置，返回 (cfg, base_url)；非自定义或无 key 返回 None。

    函数内 import 避免与 crud 层循环依赖。
    """
    from src.crud.model_config_repository import ModelConfigRepository

    cfg = await ModelConfigRepository(db).get_by_model_id(model)
    if not cfg or cfg.is_builtin or not cfg.api_key:
        return None
    return cfg, cfg.api_base_url or settings.deepseek_base_url


class LLMGateway:
    """统一 LLM 网关 —— 多提供商调度 + 格式统一。

    职责：
    1. 根据模型名自动选择提供商（Anthropic / DeepSeek+OpenAI / LiteLLM 路由）
    2. 统一 generate(一次性) 和 stream(流式) 两种调用模式
    3. 将不同提供商的响应归一化为统一的 dict 结构：
       generate → {role, content, usage}
       stream   → yield {type, delta/content/usage, ...}

    提供商选择优先级：
        1. Anthropic 直连（model 含 "claude"）
        2. DeepSeek / OpenAI 直连（model 含 "deepseek"/"gpt-"/"o1"/"o3"/"o4"）
        3. LiteLLM 适配器（50+ 提供商，需安装 litellm）
    """

    default_temperature: float = 0.7
    default_max_tokens: int = 4096

    def __init__(self) -> None:
        """初始化网关，根据 .env 配置注册各提供商的客户端。

        自动注册：
        - DEEPSEEK_API_KEY → DeepSeek 客户端
        - OPENAI_API_KEY   → OpenAI 客户端
        - ANTHROPIC_API_KEY → Anthropic 客户端
        """
        self._clients: dict[str, AsyncOpenAI] = {}
        self._anthropic: AnthropicClient | None = None

        # 按配置注册各提供商
        if settings.deepseek_api_key:
            self._clients["deepseek"] = AsyncOpenAI(
                api_key=settings.deepseek_api_key,
                base_url=settings.deepseek_base_url,
            )
        if settings.openai_api_key:
            self._clients["openai"] = AsyncOpenAI(
                api_key=settings.openai_api_key,
                base_url=settings.openai_base_url,
            )
        if settings.anthropic_api_key:
            self._anthropic = AnthropicClient(settings.anthropic_api_key)

    async def generate(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        db: AsyncSession | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """一次性生成回复（非流式）。

        Args:
            messages: 对话消息列表，OpenAI 格式。
            model: 模型名称，不传则用 LLM_DEFAULT_MODEL 配置。
            temperature: 采样温度。
            max_tokens: 最大输出 token 数。
            db: 数据库会话，非 None 时优先匹配 DB 自定义模型（OpenAI 兼容）。

        Returns:
            dict: 统一格式 {role, content, usage}。
        """
        model = model or settings.llm_default_model

        # 0. 自定义模型（DB 配置，OpenAI 兼容）→ 优先于内置提供商分支
        if db is not None:
            custom = await _get_custom_cfg(db, model)
            if custom is not None:
                cfg, base = custom
                client = AsyncOpenAI(api_key=cfg.api_key, base_url=base)
                resp = await client.chat.completions.create(
                    model=model,
                    messages=cast(list[ChatCompletionMessageParam], messages),
                    temperature=(
                        temperature
                        if temperature is not None
                        else self.default_temperature
                    ),
                    max_tokens=max_tokens or self.default_max_tokens,
                    **kwargs,
                )
                return _openai_result(resp)

        # 1. Anthropic 直连（Claude 系列）
        if self._anthropic and "claude" in model:
            return await self._anthropic.generate(
                model, messages,
                temperature=temperature, max_tokens=max_tokens,
                **kwargs,
            )

        # 2. DeepSeek / OpenAI 直连
        if "deepseek" in model or any(
            p in model for p in ("gpt-", "o1", "o3", "o4")
        ):
            client, _ = self._client(model)
            resp = await client.chat.completions.create(
                model=model,
                messages=cast(list[ChatCompletionMessageParam], messages),
                temperature=temperature if temperature is not None else self.default_temperature,
                max_tokens=max_tokens or self.default_max_tokens,
                **kwargs,
            )
            return _openai_result(resp)

        # 3. LiteLLM 路由（Google/Gemini/Qwen/GLM/Moonshot/Azure...）
        from src.gateway.litellm_adapter import LiteLLMAdapter
        if LiteLLMAdapter.check_available():
            result = await LiteLLMAdapter.generate(
                model, messages,
                temperature=temperature if temperature is not None else self.default_temperature,
                max_tokens=max_tokens or self.default_max_tokens,
                **kwargs,
            )
            if result is not None:
                return result

        raise ValueError(
            f"模型 '{model}' 未注册。"
            "支持的模型：deepseek-v4-flash, deepseek-v4-pro, "
            "gpt-4o-mini, claude-sonnet-4-20250514。"
            "安装 litellm 可支持 50+ 额外提供商。"
        )

    async def stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        db: AsyncSession | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        """流式生成回复（SSE）。

        Args:
            messages: 对话消息列表。
            model: 模型名称。
            temperature: 采样温度。
            max_tokens: 最大输出 token 数。
            db: 数据库会话，非 None 时优先匹配 DB 自定义模型（OpenAI 兼容）。

        Yields:
            dict: 流式 chunk。type 字段取值：
                  'reasoning' — 推理过程文本
                  'content'   — 文本增量
                  'tool_call' — 工具调用
                  'done'      — 流结束，含 content + usage
        """
        model = model or settings.llm_default_model

        # 0. 自定义模型（DB 配置，OpenAI 兼容）→ 优先于内置提供商分支
        if db is not None:
            custom = await _get_custom_cfg(db, model)
            if custom is not None:
                cfg, base = custom
                client = AsyncOpenAI(api_key=cfg.api_key, base_url=base)
                async for chunk in self._stream_openai(
                    client, model, messages, temperature, max_tokens, **kwargs
                ):
                    yield chunk
                return

        # 1. Anthropic 直连（Claude 系列）
        if self._anthropic and "claude" in model:
            async for chunk in self._anthropic.stream(
                model, messages,
                temperature=temperature, max_tokens=max_tokens,
                **kwargs,
            ):
                yield chunk
            return

        # 2. DeepSeek / OpenAI 直连
        if "deepseek" in model or any(
            p in model for p in ("gpt-", "o1", "o3", "o4")
        ):
            client, _ = self._client(model)
            async for chunk in self._stream_openai(
                client, model, messages, temperature, max_tokens, **kwargs
            ):
                yield chunk
            return

        # 3. LiteLLM 路由（Google/Gemini/Qwen/GLM/Moonshot/Azure...）
        from src.gateway.litellm_adapter import LITELLM_PROVIDERS, LiteLLMAdapter
        if LiteLLMAdapter.check_available() and model in LITELLM_PROVIDERS:
            async for chunk in LiteLLMAdapter.stream(
                model, messages,
                temperature=temperature if temperature is not None else self.default_temperature,
                max_tokens=max_tokens or self.default_max_tokens,
                **kwargs,
            ):
                yield chunk
            return

        raise ValueError(
            f"模型 '{model}' 未注册。安装 litellm 可支持 50+ 额外提供商。"
        )

    async def _stream_openai(
        self,
        client: AsyncOpenAI,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float | None,
        max_tokens: int | None,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        """调用 OpenAI 兼容客户端流式生成，逐 chunk 产出统一格式。

        deepseek/gpt 内置分支与 DB 自定义模型分支共用，避免重复实现。
        """
        # **kwargs 使 mypy 无法解析 create 的流式重载，返回值窄化为流式类型
        stream = cast(
            AsyncStream[ChatCompletionChunk],
            await client.chat.completions.create(
                model=model,
                messages=cast(list[ChatCompletionMessageParam], messages),
                temperature=temperature if temperature is not None else self.default_temperature,
                max_tokens=max_tokens or self.default_max_tokens,
                stream=True,
                **kwargs,
            ),
        )

        # 累积内容 + 推理过程
        full_content = ""
        full_reasoning = ""
        async for chunk in stream:
            delta = chunk.choices[0].delta
            assert delta is not None
            # 推理内容（V4 系/o1/o3/o4 等推理模型；SDK 类型未声明，getattr 安全访问）
            reasoning = getattr(delta, "reasoning_content", None)
            if reasoning:
                full_reasoning += reasoning
                yield {"type": "reasoning", "delta": reasoning}
            # 普通文本增量
            if delta.content:
                full_content += delta.content
                yield {"type": "content", "delta": delta.content}
            # 工具调用增量（index 供调用方按槽位合并 arguments 增量）
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    yield {
                        "type": "tool_call",
                        "index": tc.index,
                        "id": tc.id,
                        "name": tc.function.name if tc.function else "",
                        "arguments": (
                            tc.function.arguments if tc.function else ""
                        ),
                    }

        # ── 流结束：发送 done chunk ──
        done: dict[str, Any] = {"type": "done", "content": full_content}
        if full_reasoning:
            done["reasoning_content"] = full_reasoning
        if chunk.usage:
            done_usage: dict[str, Any] = {
                "prompt_tokens": chunk.usage.prompt_tokens,
                "completion_tokens": chunk.usage.completion_tokens,
                "total_tokens": chunk.usage.total_tokens,
            }
            rt = _usage_reasoning_tokens(chunk.usage)
            if rt is not None:
                done_usage["reasoning_tokens"] = rt
            done["usage"] = done_usage
        yield done

    def _client(self, model: str) -> tuple[AsyncOpenAI, str]:
        """根据模型名获取对应的 OpenAI 兼容客户端。

        Args:
            model: 模型名称。

        Returns:
            tuple[AsyncOpenAI, str]: (客户端实例, 实际使用的模型名)。
        """
        if "deepseek" in model:
            if "deepseek" not in self._clients:
                raise ValueError("DEEPSEEK_API_KEY 未配置")
            return self._clients["deepseek"], model
        if "openai" in self._clients:
            return self._clients["openai"], model
        raise ValueError(
            f"模型 '{model}' 对应的提供商未注册或缺少 API Key"
        )


# ── 模块级单例 ──
_gateway: LLMGateway | None = None


def get_gateway() -> LLMGateway:
    """获取 LLMGateway 单例（惰性初始化）。

    Returns:
        LLMGateway: 全局唯一的网关实例。
    """
    global _gateway
    if _gateway is None:
        _gateway = LLMGateway()
    return _gateway
