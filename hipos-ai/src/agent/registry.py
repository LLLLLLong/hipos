"""工具注册机制 —— Agent 通过统一接口调用内置工具。

每个工具包含 name、description、parameters 和 call 函数。
description 是 LLM 决定是否调用该工具的唯一依据，必须精准。
"""

import inspect
from collections.abc import Awaitable, Callable
from typing import Any


class Tool:
    """注册到 Tool Registry 的工具。"""

    def __init__(
        self,
        name: str,
        description: str,
        func: Callable[..., str | Awaitable[str]],
        parameters: dict[str, Any] | None = None,
    ) -> None:
        """初始化工具定义。

        Args:
            name: 工具名称，Agent 通过此名称调用工具。
            description: 工具描述，LLM 据此判断是否使用该工具。
            func: 工具执行函数，接收关键字参数并返回字符串。
            parameters: JSON Schema 格式的参数定义，为空则默认无参数。
        """
        self.name = name
        self.description = description
        self.func = func
        self.parameters = parameters or {
            "type": "object",
            "properties": {},
            "required": [],
        }

    def openai_schema(self) -> dict[str, Any]:
        """转为 OpenAI function calling 格式。"""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    """工具注册中心 —— 管理所有可用工具。"""

    def __init__(self) -> None:
        """初始化工具注册中心。"""
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """注册工具到注册中心。

        Args:
            tool: 待注册的 Tool 实例。

        Raises:
            ValueError: 工具名已存在时抛出。
        """
        if tool.name in self._tools:
            raise ValueError(f"工具 '{tool.name}' 已注册")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        """按名称获取已注册的工具。

        Args:
            name: 工具名称。

        Returns:
            对应的 Tool 实例，不存在则返回 None。
        """
        return self._tools.get(name)

    def list_schemas(self) -> list[dict[str, Any]]:
        """返回所有工具的 OpenAI function calling schema。"""
        return [t.openai_schema() for t in self._tools.values()]

    async def invoke(self, name: str, arguments: dict[str, Any]) -> str:
        """调用指定工具并返回结果字符串。"""
        tool = self._tools.get(name)
        if not tool:
            return f"错误：工具 '{name}' 不存在"
        try:
            result = tool.func(**arguments)
            # 兼容 async 工具（如 knowledge_search）：运行时 await 返回的协程，同步工具不受影响
            if inspect.isawaitable(result):
                result = await result
            return str(result) if not isinstance(result, str) else result
        except Exception as exc:
            return f"工具调用失败：{exc}"


# 全局注册中心
registry = ToolRegistry()
