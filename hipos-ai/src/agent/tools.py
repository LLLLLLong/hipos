"""内置工具 —— 随 Agent 启动自动注册的基础工具。

工具级别权限控制 —— register_builtin_tools(allowed_tools=['calculator'])
仅注册调用方有权使用的工具。
"""

import asyncio
import json
from contextvars import ContextVar
from datetime import datetime

from src.agent.registry import Tool, registry
from src.agent.sandbox import (
    file_read as _sandbox_read,
)
from src.agent.sandbox import (
    file_write as _sandbox_write,
)
from src.agent.sandbox import (
    run_python,
    workspace_var,
)
from src.services.retrieval_boundary import RetrievalSubject, resolve_sources


def _calculator(expression: str) -> str:
    """安全地计算数学表达式（仅允许数字和基本运算符）。

    Args:
        expression: 数学表达式字符串，如 '2+3*4'。

    Returns:
        str: 计算结果或错误信息。
    """
    allowed = set("0123456789+-*/().% ")
    sanitized = "".join(c for c in expression if c in allowed)
    if not sanitized or sanitized.isspace():
        return "请输入有效的数学表达式"
    try:
        return str(eval(sanitized, {"__builtins__": {}}, {}))
    except Exception as exc:
        return f"计算错误：{exc}"


def _current_time() -> str:
    """获取当前日期和时间。

    Returns:
        str: 格式为 'YYYY-MM-DD HH:MM:SS' 的时间字符串。
    """
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _json_parser(text: str, path: str = "$") -> str:
    """解析 JSON 文本或按路径提取嵌套字段。

    Args:
        text: JSON 格式的文本字符串。
        path: JSON 路径表达式，'$' 表示根节点，'$.key1.key2' 表示嵌套访问。
              支持数组索引，如 '$.items.0.name'。

    Returns:
        str: 格式化后的 JSON 字符串或字段值。解析失败返回错误信息。
    """
    try:
        data = json.loads(text)
        if path == "$":
            return json.dumps(data, ensure_ascii=False, indent=2)
        keys = path.lstrip("$.").split(".")
        for k in keys:
            if isinstance(data, list):
                data = data[int(k)]
            else:
                data = data.get(k, {})
        return json.dumps(data, ensure_ascii=False) if isinstance(data, (dict, list)) else str(data)
    except Exception as exc:
        return f"JSON 解析错误：{exc}"


# 检索主体运行上下文：react_agent 注入外部主体时置位；缺省 None（站内/纯逻辑）→ 全量
retrieval_subject_var: ContextVar[RetrievalSubject | None] = ContextVar(
    "retrieval_subject", default=None
)


async def _knowledge_sources_for_subject() -> set[str] | None:
    """按运行上下文主体解析检索白名单：无注入/站内 → 全量（现状）；外部 → 授权集合并集。"""
    subject = retrieval_subject_var.get()
    if subject is None or not subject.is_external:
        return None
    from src.infra.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        return await resolve_sources(db, subject, None)


async def _knowledge_search(query: str, top_k: int = 5) -> str:
    """检索知识库并返回相关文档片段（async；registry.invoke 运行时 await 协程）。

    外部主体（经 react_agent 注入）仅检索被授权集合；无注入/站内 → 全量。

    Args:
        query: 检索问题。
        top_k: 返回条数，默认 5。

    Returns:
        str: 拼接好的检索结果文本；无结果或检索失败返回提示。
    """
    try:
        from src.rag.pipeline import get_rag

        # 直接 await 而非 asyncio.run：asyncio.run 在已运行事件循环内必抛 RuntimeError
        sources = await _knowledge_sources_for_subject()
        results = await get_rag().search(query, top_k=top_k, use_rerank=True, sources=sources)
    except Exception as exc:
        return f"知识库检索失败：{exc}"

    if not results:
        return "知识库中没有找到相关信息。"
    return "\n\n".join(
        f"[来源{i + 1}] {r.get('content', '')}" for i, r in enumerate(results)
    )


_BUILTIN_TOOLS = [
    Tool(
        name="calculator",
        description="计算数学表达式。用法：calculator(expression='2+3*4')",
        func=_calculator,
        parameters={
            "type": "object",
            "properties": {"expression": {"type": "string", "description": "数学表达式"}},
            "required": ["expression"],
        },
    ),
    Tool(
        name="current_time",
        description="获取当前日期和时间",
        func=lambda **k: _current_time(),
    ),
    Tool(
        name="json_parser",
        description="解析 JSON 文本或提取 JSON 字段。用法：json_parser(text='{...}', path='$.key')",
        func=_json_parser,
        parameters={
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "JSON 文本"},
                "path": {"type": "string", "default": "$", "description": "JSON 路径"},
            },
            "required": ["text"],
        },
    ),
    Tool(
        name="knowledge_search",
        description=(
            "检索知识库，返回与问题相关的文档片段。用法："
            "knowledge_search(query='问题', top_k=5)"
        ),
        func=_knowledge_search,
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索问题"},
                "top_k": {"type": "integer", "default": 5, "description": "返回条数"},
            },
            "required": ["query"],
        },
    ),
]


async def _python_exec(code: str) -> str:
    """在受限沙箱执行代码，格式化 stdout/stderr/退出码/产物。

    Args:
        code: 待执行 Python 代码。

    Returns:
        str: 退出码 + stdout + stderr + 生成文件列表。
    """
    # to_thread 避免 subprocess 阻塞事件循环（最长 timeout 秒）
    result = await asyncio.to_thread(run_python, code, workspace_var.get())
    parts = [f"退出码: {result.exit_code}"]
    if result.stdout:
        parts.append("stdout:\n" + result.stdout)
    if result.stderr:
        parts.append("stderr:\n" + result.stderr)
    if result.artifacts:
        parts.append("生成文件: " + ", ".join(result.artifacts))
    return "\n".join(parts)


def _file_read(path: str) -> str:
    """读取当前工作区文件。"""
    return _sandbox_read(path, workspace_var.get())


def _file_write(path: str, content: str) -> str:
    """写入当前工作区文件。"""
    return _sandbox_write(path, content, workspace_var.get())


_ANALYSIS_TOOLS = [
    Tool(
        name="python_exec",
        description=(
            "在受限 Python 沙箱中执行数据分析代码。工作区已就绪，文件用相对路径访问。"
            "可用标准库（csv/statistics/json）或 pandas/matplotlib（若已安装）分析数据；"
            "生成图表用 matplotlib 保存 PNG 到工作区（如 plt.savefig('chart.png')）。"
            "禁止 import os/sys/subprocess/socket/urllib/requests，禁止直接 open 文件。"
            "返回退出码、stdout、stderr 与生成文件列表。"
        ),
        func=_python_exec,
        parameters={
            "type": "object",
            "properties": {
                "code": {"type": "string", "description": "要执行的 Python 代码"},
            },
            "required": ["code"],
        },
    ),
    Tool(
        name="file_read",
        description=(
            "读取工作区文件内容。path 为工作区内相对路径（如 'sales.csv'），"
            "禁止 ../ 或绝对路径逃逸出工作区。"
        ),
        func=_file_read,
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "工作区内的文件相对路径"},
            },
            "required": ["path"],
        },
    ),
    Tool(
        name="file_write",
        description=(
            "写入文本文件到工作区。path 为相对路径（如 'analysis.py' 或 'result.txt'），"
            "content 为文件内容。用于保存生成的脚本或分析结果。"
        ),
        func=_file_write,
        parameters={
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "工作区内相对路径"},
                "content": {"type": "string", "description": "文件内容"},
            },
            "required": ["path", "content"],
        },
    ),
]


def register_analysis_tools() -> None:
    """注册数据分析工具（幂等）：python_exec / file_read / file_write。"""
    if registry.get("python_exec"):
        return
    for tool in _ANALYSIS_TOOLS:
        registry.register(tool)


def register_builtin_tools(allowed_tools: list[str] | None = None) -> None:
    """注册内置工具（幂等）。

    Args:
        allowed_tools: 允许的工具名列表。None=全部，[]=无，['calculator']=仅计算器。
    """
    if registry.get("calculator"):
        return

    allowed = set(allowed_tools) if allowed_tools is not None else None
    for tool in _BUILTIN_TOOLS:
        if allowed is None or tool.name in allowed:
            registry.register(tool)
