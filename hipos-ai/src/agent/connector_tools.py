"""连接器动作工具 —— 供 ReAct agent 按业务语义调用 connector actions。

补「供模型调用」半未做：list_connector_actions 列已启用目录 / call_connector_action
执行，统一复用 workflow_executor.exec_connector 动作分支（参数 schema 校验 + SSRF +
幂等 + ConnectorCall/审计落库），授权面零旁路对齐动作授权闸：
  - workflow 内 agent 节点：react_agent 注入 workflow 归属（connector_subject_var）
    → 工具带 workflow_id → 与画布 connector 节点同一口径（命中 (workflow,connector,
    action) grant 且 max_danger 覆盖才放行 write/destructive）。
  - 独立 agent（无 workflow 归属）：subject=None → write/destructive 前置拦截
    （默认只读封顶，落 denied 记录 + 审计，不产生外呼）；read 动作按动作授权闸放行。
工具调用显式不传 _usage_hitl：值守挂起只属 workflow 主循环，agent 循环内吞 pending
step 会绕过 HITL——一律走立即拒绝面，不留审批旁路。
"""

import json
import logging
import uuid
from contextvars import ContextVar

from src.agent.registry import Tool, registry

logger = logging.getLogger(__name__)

# 连接器动作的 workflow 归属运行上下文：react_agent 注入工作流主体时置位；
# 缺省 None（独立 agent / 站内纯逻辑）→ 工具按无流程归属执行（写/破坏性被拦截）。
connector_subject_var: ContextVar[uuid.UUID | None] = ContextVar(
    "connector_subject", default=None
)

# 不可执行分级提示（无 workflow 主体时 write/destructive 会被拦截）
_ACTION_WRITE_NEEDS_WORKFLOW = (
    "写/破坏性动作需在已授权的工作流内执行（独立对话不开放写外部系统），"
    "可将该动作配置为工作流连接器节点后运行"
)


def _payload_value_to_str(value: object) -> str:
    """把调用方给出的类型化参数值还原为节点 params 的字符串形态。

    与 connector_service._stringify_payload_value 同逻辑——此处独立内联避免
    connector_tools → connector_service（其顶层 import workflow_executor，而
    workflow_executor 顶层 import 本模块）形成环依赖。
    """
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


def _params_summary(params_schema: object) -> str:
    """把动作 params_schema 压成单行参数字符串（供目录文本，控制 token）。"""
    parts: list[str] = []
    schema = params_schema if isinstance(params_schema, list) else []
    for spec in schema:
        if not isinstance(spec, dict):
            continue
        name = str(spec.get("name") or "").strip()
        if not name:
            continue
        ptype = str(spec.get("type") or "string")
        parts.append(f"{name}:{ptype}" + ("(必填)" if spec.get("required") else ""))
    return " ".join(parts) if parts else "无参数"


async def _list_connector_actions() -> str:
    """列出已启用连接器及其动作目录（供模型挑选动作并组织参数）。"""
    from sqlalchemy import select

    from src.infra.database import AsyncSessionLocal
    from src.models.connector import Connector, ConnectorAction

    try:
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(Connector, ConnectorAction)
                    .join(
                        ConnectorAction,
                        ConnectorAction.connector_id == Connector.id,
                    )
                    .where(
                        Connector.is_active.is_(True),
                        ConnectorAction.is_active.is_(True),
                    )
                    .order_by(Connector.name, ConnectorAction.code)
                )
            ).all()
    except Exception:
        # 目录读取失败属内部故障，透 exc 会给模型无端内部细节——固定文案 + 服务端留痕
        logger.warning("连接器动作目录读取失败", exc_info=True)
        return "动作目录读取失败（请稍后重试）"

    if not rows:
        return "暂无已启用的连接器动作。"

    lines: list[str] = []
    for connector, action in rows:
        danger = action.danger or "read"
        lines.append(
            f"[{connector.name} · {connector.code} · {connector.id}] "
            f"{danger} {action.code} {action.name or ''} "
            f"「{action.description or ''}」 参数: {_params_summary(action.params_schema)}"
        )
    note = "危险级: read=可直接执行; write/destructive=需已授权工作流内执行。"
    return "可用连接器动作目录：\n" + "\n".join(lines) + f"\n\n{note}"


async def _call_connector_action(
    connector_id: str,
    action_code: str,
    params: dict[str, object] | None = None,
) -> str:
    """按业务语义执行一个连接器动作（复用 exec_connector 动作分支，受授权闸约束）。

    连接器以 list_connector_actions 返回的 id 定位（UUID）；动作 code 全局唯一。
    workflow 归属取当前 connector_subject_var（react_agent 注入），缺省 None 即
    独立 agent → 写/破坏性动作被前置拦截，read 放行。
    """
    from src.agent.workflow_executor import exec_connector
    from src.crud.connector_action_repository import ConnectorActionRepository
    from src.crud.connector_repository import ConnectorRepository
    from src.infra.database import AsyncSessionLocal

    try:
        connector_uuid = uuid.UUID(str(connector_id).strip())
    except (ValueError, TypeError):
        return "错误：connector_id 无效，请用 list_connector_actions 查询后原样传入"
    if not str(action_code or "").strip():
        return "错误：缺少 action_code"

    # 读段独立会话（exec_connector 内部自带会话；外层先关避免同库连接叠加）
    async with AsyncSessionLocal() as db:
        connector = await ConnectorRepository(db).get_by_id(connector_uuid)
        if connector is None or not bool(connector.is_active):
            return "错误：连接器不存在或未启用"
        action = await ConnectorActionRepository(db).get_by_code(str(action_code).strip())
        if action is None or not bool(action.is_active):
            return "错误：动作不存在或未启用"
        if action.connector_id != connector_uuid:
            return "错误：动作不属于该连接器"
        danger = action.danger or "read"
        action_id = str(action.id)
        connector_code = connector.code or ""

    if danger != "read" and connector_subject_var.get() is None:
        # 独立 agent 前置拦截（必须）：executor 闸对无 workflow 归属的调用整体跳过
        #（retry/replay 零回归语义），此处不拦 write/destructive 会成裸外呼后门。
        # 落 denied ConnectorCall + 审计留痕（与 executor 拒绝面同款），确保
        # 独立 agent 的写尝试也进入对账视图，可事后补授权或改走工作流。
        from src.core.audit import log_audit
        from src.crud.connector_repository import ConnectorCallRepository

        try:
            async with AsyncSessionLocal() as adb:
                denied_call = await ConnectorCallRepository(adb).create(
                    {
                        "connector_id": connector_uuid,
                        "workflow_id": None,
                        # action_id 列为 UUID —— 传 ORM 对象而非 str（str 触发 hex 类型错误）
                        "action_id": action.id,
                        "action_code": str(action_code).strip(),
                        "status": "denied",
                        "request_payload": dict(params or {}),
                        "error": f"agent 独立调用 {_ACTION_WRITE_NEEDS_WORKFLOW}",
                        "duration_ms": 0,
                    }
                )
                await log_audit(
                    adb,
                    user_id=None,
                    action="connector_action_denied",
                    resource="connector_call",
                    resource_id=str(denied_call.id),
                    detail=(
                        f"connector={connector_uuid} action={action_code} "
                        f"danger={danger} agent 独立调用无流程归属拒绝"
                    ),
                    status="denied",
                )
                await adb.commit()
        except Exception:
            logger.warning("agent 独立写动作被拒记录落库失败: %s", action_code, exc_info=True)
        return f"拒绝执行 {action_code}：{_ACTION_WRITE_NEEDS_WORKFLOW}"

    rendered_params = [
        {"name": str(key), "value": _payload_value_to_str(value)}
        for key, value in (params or {}).items()
    ]
    subject = connector_subject_var.get()
    context: dict[str, object] = {}
    if subject is not None:
        # 只带 workflow 归因、显式不带 _usage_hitl：agent 循环内不走值守挂起分流
        context["_usage_workflow_id"] = str(subject)

    try:
        step = await exec_connector(
            f"agent:{connector_code}:{action_code}",
            {
                "connector_id": str(connector_id).strip(),
                "action_id": action_id,
                "async_mode": False,
                "params": rendered_params,
            },
            context,
        )
    except Exception:
        # 不把内部异常透出（防堆栈/密钥外泄），executor 正常路径已包 try/except，
        # 此 catch 兜底罕见未预期异常——固定文案 + 服务端留痕
        logger.warning(
            "connector 动作执行未预期异常: connector=%s action=%s",
            connector_code,
            action_code,
            exc_info=True,
        )
        return "连接器动作执行失败（内部错误，已记录，可稍后重试）"

    status = str(step.get("status") or "")
    if status == "ok":
        body = str(step.get("result") or "")
        return body if body else "动作已执行（外部系统无返回内容）。"
    if status == "denied":
        hint = (
            "该动作需当前工作流已授权（connector 动作管理 → 流程授权）后重试。"
            if subject is not None
            else _ACTION_WRITE_NEEDS_WORKFLOW
        )
        return f"{step.get('result')}。{hint}"
    return f"连接器动作执行失败：{step.get('error') or '未知错误'}"


_CONNECTOR_ACTION_TOOLS = [
    Tool(
        name="list_connector_actions",
        description=(
            "列出可调用的外部连接器动作目录（连接器 id/动作 code/危险级/参数说明）。"
            "需要调用外部系统动作前先查此目录，call_connector_action 的参数须取自这里。"
            "危险级 read 可直接执行；write/destructive 仅当运行于已授权工作流内时可用。"
        ),
        func=_list_connector_actions,
    ),
    Tool(
        name="call_connector_action",
        description=(
            "按业务语义执行外部连接器动作（非裸拼 REST）。用法："
            "call_connector_action(connector_id='<list_connector_actions 返回的 id>', "
            "action_code='<动作 code>', params={'参数名': 值})。"
            "write/destructive 动作仅当运行于已授权工作流内可执行，否则会被拒绝"
            "（独立对话只读封顶）；被拒后不要反复重试，应向用户说明需要工作流授权。"
        ),
        func=_call_connector_action,
        parameters={
            "type": "object",
            "properties": {
                "connector_id": {
                    "type": "string",
                    "description": "连接器 id，来自 list_connector_actions",
                },
                "action_code": {
                    "type": "string",
                    "description": "动作语义 code，来自 list_connector_actions",
                },
                "params": {
                    "type": "object",
                    "description": "动作参数（键名对齐该动作 params_schema）",
                },
            },
            "required": ["connector_id", "action_code"],
        },
    ),
]


def register_connector_action_tools() -> None:
    """注册连接器动作工具（幂等）：list_connector_actions / call_connector_action。

    工具权限挂 connector:read（见 permissions.BUILTIN_TOOL_PERMISSIONS）：admin 自动
    全放行；无 connector 角色的用户经 /agent/tools 与 /agent/run 过滤后不可见/不可用。
    """
    if registry.get("list_connector_actions"):
        return
    for tool in _CONNECTOR_ACTION_TOOLS:
        registry.register(tool)
