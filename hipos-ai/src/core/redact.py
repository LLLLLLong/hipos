"""工作流敏感字段脱敏 —— 序列化到 API 响应前剥离凭据/提示词/源码，保留结构元数据。"""

from typing import Any

HIDDEN = "(已隐藏)"

# 各节点类型 data 中需剥离的敏感字段
_NODE_REDACT_KEYS = {
    "llm": ("user_prompt", "system_prompt", "prompt"),
    "agent": ("prompt", "system_prompt"),
    "http": ("headers",),
    "code": ("code",),
}

# 执行步骤中需剥离的敏感字段（LLM/Agent 节点渲染后提示词全文）
_STEP_REDACT_KEYS = ("prompt", "system_prompt")


def redact_flow_definition(flow_definition: Any) -> Any:
    """剥离流程定义中 LLM/Agent 节点提示词、HTTP 节点请求头、Code 节点源码。

    保留节点类型/位置/状态等元数据，仅替换敏感字段为标记。
    """
    if not isinstance(flow_definition, dict):
        return flow_definition
    nodes = flow_definition.get("nodes")
    if not isinstance(nodes, list):
        return flow_definition
    redacted = dict(flow_definition)
    redacted["nodes"] = []
    for node in nodes:
        if not isinstance(node, dict):
            redacted["nodes"].append(node)
            continue
        n = dict(node)
        data = n.get("data")
        if isinstance(data, dict):
            d = dict(data)
            for key in _NODE_REDACT_KEYS.get(d.get("nodeType", ""), ()):
                if d.get(key):
                    d[key] = HIDDEN
            n["data"] = d
        redacted["nodes"].append(n)
    return redacted


def redact_steps(steps: Any) -> Any:
    """剥离执行步骤中的渲染后提示词等敏感字段（含并行/循环嵌套子步骤）。"""
    if not isinstance(steps, list):
        return steps
    out = []
    for step in steps:
        if not isinstance(step, dict):
            out.append(step)
            continue
        s = dict(step)
        for key in _STEP_REDACT_KEYS:
            if s.get(key):
                s[key] = HIDDEN
        for key in ("child_steps", "iteration_steps"):
            if key in s:
                s[key] = redact_steps(s[key])
        out.append(s)
    return out
