"""工作流相关请求模型。"""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# 流程定义大小限制
_MAX_FLOW_NODES = 200
_MAX_FLOW_BYTES = 512 * 1024

# connector 节点调用模式：同步 / 异步通知 / 异步等待回调
_CONNECTOR_MODES = {"sync", "async", "async_wait"}


def _connector_node_error(node: dict[str, Any]) -> str | None:
    """校验 connector 节点 data 的结构化字段；旧字段保持兼容。

    新结构：{mode: sync|async|async_wait, callback: {timeout_seconds, output_ref}}。
    未提供 mode/callback 的旧节点继续放行，执行器按旧字段推导。
    """
    data = node.get("data")
    if not isinstance(data, dict) or data.get("nodeType") != "connector":
        return None
    node_id = str(node.get("id") or "?")
    mode = data.get("mode")
    if mode is not None:
        if not isinstance(mode, str) or mode not in _CONNECTOR_MODES:
            return f"connector 节点 {node_id} 的 mode 不合法（sync/async/async_wait）"
    callback = data.get("callback")
    if callback is not None:
        if not isinstance(callback, dict):
            return f"connector 节点 {node_id} 的 callback 必须是对象"
        timeout = callback.get("timeout_seconds", 3600)
        try:
            timeout_int = int(timeout)
        except (TypeError, ValueError):
            return f"connector 节点 {node_id} 的 callback.timeout_seconds 必须是整数"
        if timeout_int < 10 or timeout_int > 604800:
            return f"connector 节点 {node_id} 的 callback.timeout_seconds 需在 10~604800"
        output_ref = callback.get("output_ref", "callback_payload")
        if not isinstance(output_ref, str) or not output_ref.strip():
            return f"connector 节点 {node_id} 的 callback.output_ref 不能为空"
    return None


def _flow_definition_error(v: dict[str, Any] | None) -> str | None:
    """返回流程定义超限/结构错误原因；合规返回 None。"""
    if v is None:
        return None
    if not isinstance(v, dict):
        return "flow_definition 必须是对象"
    nodes = v.get("nodes")
    if isinstance(nodes, list):
        if len(nodes) > _MAX_FLOW_NODES:
            return f"节点数超过上限（{_MAX_FLOW_NODES}）"
        for node in nodes:
            if not isinstance(node, dict):
                continue
            error = _connector_node_error(node)
            if error:
                return error
    if len(json.dumps(v, ensure_ascii=False).encode("utf-8")) > _MAX_FLOW_BYTES:
        return "流程定义超过大小限制（512KB）"
    return None


def _check_flow_definition(v: dict[str, Any] | None) -> dict[str, Any] | None:
    """校验流程定义上限（节点数 ≤ 200、体积 ≤ 512KB）；超限抛 ValueError。"""
    error = _flow_definition_error(v)
    if error:
        raise ValueError(error)
    return v


class CreateWorkflowRequest(BaseModel):
    """创建工作流请求体（含流程定义，受节点/体积上限校验）。"""

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=512)
    flow_definition: dict[str, Any] | None = None

    @field_validator("flow_definition")
    @classmethod
    def _validate_flow_definition(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        """Pydantic 字段校验钩子：委托 _check_flow_definition 做大小上限校验。"""
        return _check_flow_definition(v)


class UpdateWorkflowRequest(BaseModel):
    """更新工作流请求体（字段可选）。"""

    name: str | None = Field(None, max_length=128)
    description: str | None = Field(None, max_length=512)
    flow_definition: dict[str, Any] | None = None
    status: str | None = Field(None, pattern="^(draft|active)$")
    is_active: bool | None = None

    @field_validator("flow_definition")
    @classmethod
    def _validate_flow_definition(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        """Pydantic 字段校验钩子：委托 _check_flow_definition 做大小上限校验。"""
        return _check_flow_definition(v)


class RunWorkflowRequest(BaseModel):
    """执行工作流请求体（流程入参映射）。"""

    inputs: dict[str, str] = Field(
        default_factory=dict, description="流程入参，键对应开始节点的输入变量"
    )


class ResumeWorkflowRequest(BaseModel):
    """人工断点续跑请求体（awaiting 审批/输入）。"""

    decision: Literal["approve", "reject"] = Field(
        ..., description="approve=通过（注入 inputs 续跑）；reject=拒绝（中止流程）"
    )
    inputs: dict[str, Any] | None = Field(
        default=None, description="审批注入值，键为断点配置的 context 变量名（ref）"
    )
