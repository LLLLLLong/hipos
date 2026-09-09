"""工作流相关请求模型。"""

import json
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

# 流程定义大小限制
_MAX_FLOW_NODES = 200
_MAX_FLOW_BYTES = 512 * 1024


def _flow_definition_error(v: dict[str, Any] | None) -> str | None:
    """返回流程定义超限原因；合规返回 None。"""
    if v is None:
        return None
    if not isinstance(v, dict):
        return "flow_definition 必须是对象"
    nodes = v.get("nodes")
    if isinstance(nodes, list) and len(nodes) > _MAX_FLOW_NODES:
        return f"节点数超过上限（{_MAX_FLOW_NODES}）"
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
