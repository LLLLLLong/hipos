"""LiteLLM 适配器 —— 可选后端，一键支持 50+ LLM 提供商。

安装：pip install litellm
使用：LLMGateway 自动检测 LiteLLM 是否已安装，已安装则通过它路由所有未注册模型。

对比直接 SDK 调用：
  - openai SDK 直连: 快、轻量、无需额外依赖（DeepSeek/OpenAI 首选）
  - LiteLLM 路由:   覆盖 50+ 提供商、自动重试/降级/成本追踪
"""

import logging
from collections.abc import AsyncIterator
from typing import Any

logger = logging.getLogger("litellm")

# 50+ 提供商列表（供前端模型选择器使用）
LITELLM_PROVIDERS: dict[str, str] = {
    # OpenAI 兼容
    "deepseek-v4-flash": "DeepSeek V4",
    "deepseek-v4-pro": "DeepSeek V4 Pro",
    "gpt-4o-mini": "OpenAI GPT-4o Mini",
    "gpt-4o": "OpenAI GPT-4o",
    "gpt-4": "OpenAI GPT-4",
    # Anthropic
    "claude-sonnet-4-20250514": "Anthropic Claude Sonnet 4",
    "claude-3-5-sonnet": "Anthropic Claude 3.5 Sonnet",
    "claude-3-haiku": "Anthropic Claude 3 Haiku",
    # Google
    "gemini-2.0-flash": "Google Gemini 2.0 Flash",
    "gemini-1.5-pro": "Google Gemini 1.5 Pro",
    # 国产模型
    "qwen-max": "通义千问 Max",
    "qwen-plus": "通义千问 Plus",
    "glm-4": "智谱 GLM-4",
    "moonshot-v1-8k": "月之暗面 Moonshot",
    "yi-large": "零一万物 Yi-Large",
    # 开源模型（需配合 vLLM/Ollama）
    "llama-3-70b": "Meta Llama 3 70B",
    "mixtral-8x7b": "Mistral Mixtral 8x7B",
    # Azure
    "azure/gpt-4o": "Azure GPT-4o",
}


class LiteLLMAdapter:
    """LiteLLM 适配器 —— 当提供商未在本地 ASyncOpenAI 客户端中注册时使用。"""

    _available: bool = False

    @classmethod
    def check_available(cls) -> bool:
        """检测 LiteLLM 是否已安装。"""
        if cls._available:
            return True
        try:
            import litellm  # noqa: F401
            cls._available = True
            logger.info("LiteLLM detected — 50+ providers available")
        except ImportError:
            logger.debug("LiteLLM not installed — using direct SDK only")
        return cls._available

    @classmethod
    def list_models(cls) -> list[dict[str, Any]]:
        """列出所有可通过 LiteLLM 调用的模型。"""
        if not cls.check_available():
            return []
        return [
            {"id": model_id, "name": name,
             "provider": (
                 model_id.split("/")[0]
                 if "/" in model_id
                 else model_id.split("-")[0]
             )}
            for model_id, name in LITELLM_PROVIDERS.items()
        ]

    @classmethod
    async def generate(
        cls,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> dict[str, Any] | None:
        """通过 LiteLLM 一次性生成。返回 None 表示模型不在 LiteLLM 注册表中。"""
        if model not in LITELLM_PROVIDERS:
            return None

        try:
            import litellm
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                **kwargs,
            )
            usage = response.get("usage", {}) or {}
            return {
                "role": "assistant",
                "content": response.choices[0].message.content or "",
                "usage": {
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "total_tokens": usage.get("total_tokens", 0),
                },
            }
        except Exception as exc:
            raise RuntimeError(f"LiteLLM 调用失败 ({model}): {str(exc)[:200]}") from exc

    @classmethod
    async def stream(
        cls,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        **kwargs: Any,
    ) -> AsyncIterator[dict[str, Any]]:
        """通过 LiteLLM 流式生成。模型不在注册表中时 yield 错误。"""
        if model not in LITELLM_PROVIDERS:
            yield {"type": "error", "error": f"模型 '{model}' 不在 LiteLLM 注册表中"}
            return

        try:
            import litellm
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
                **kwargs,
            )
            full_content = ""
            usage_info = None
            async for chunk in response:
                delta = chunk.choices[0].delta
                if delta.content:
                    full_content += delta.content
                    yield {"type": "content", "delta": delta.content}
                # 推理内容（DeepSeek/Qwen 等推理模型，与 llm.py _stream_openai 对齐；
                # LiteLLM 透传 OpenAI 兼容 delta，SDK 未声明扩展字段用 getattr 安全访问）
                reasoning = getattr(delta, "reasoning_content", None)
                if reasoning:
                    yield {"type": "reasoning", "delta": reasoning}
                if hasattr(chunk, "usage") and chunk.usage:
                    usage_info = {
                        "prompt_tokens": chunk.usage.prompt_tokens or 0,
                        "completion_tokens": chunk.usage.completion_tokens or 0,
                        "total_tokens": chunk.usage.total_tokens or 0,
                    }
            done: dict[str, Any] = {"type": "done", "content": full_content}
            if usage_info:
                done["usage"] = usage_info
            yield done
        except Exception as exc:
            yield {"type": "error", "error": str(exc)[:200]}
