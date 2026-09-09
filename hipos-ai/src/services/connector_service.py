"""连接器出站调用编排 —— 失败重试 + 被拒授权重放。

按 ConnectorCall 记录重建请求 → 复用 workflow executor 的 exec_connector
（真实外呼 + 幂等去重守卫）→ 就地回写该记录（retry_call_id），不新增历史噪音。
仅 status=failed 可走失败重试；status=denied 不属失败、补授权后经 /denied-replay
重放（upsert grant 后再以 retry_call_id 原地重跑）；动作/连接器缺失返回 409 语义。
"""

import json
import logging
import uuid
from typing import Any

from src.agent.workflow_executor import exec_connector
from src.core.audit import log_audit
from src.crud.connector_action_repository import ConnectorActionRepository
from src.crud.connector_grant_repository import ConnectorActionGrantRepository
from src.crud.connector_repository import (
    ConnectorCallRepository,
    ConnectorRepository,
)
from src.models.connector import Connector, ConnectorAction, ConnectorCall

logger = logging.getLogger(__name__)


class ConnectorRetryError(Exception):
    """重试前置校验失败——携带 HTTP 语义，由接入层映射状态码。"""

    def __init__(self, status_code: int, detail: str) -> None:
        """记录 HTTP 状态码与对外固定文案。"""
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def _stringify_payload_value(value: Any) -> str:
    """把记录里已类型化的请求体值还原为节点 params 的字符串形态。

    dict/list 走 JSON 串、bool 走 true/false、其余 str()——schema 校验的
    _coerce_action_value 能精确还原同一类型值，保证重试请求与失败请求一致。
    """
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _rebuild_node_data(
    call: ConnectorCall, connector: Connector, action: ConnectorAction
) -> dict[str, Any]:
    """把失败调用记录重建为 connector 节点 data（供 exec_connector 重放同一请求）。

    request_payload 是 field_map 后、schema 校验后的最终发送体：逆 field_map 还原
    业务参数名（无映射则同名）；幂等动作复用原记录幂等键——重试不换 key，
    去重守卫才能拦截并发重复消费。
    """
    # 逆映射无歧义：request_body 为 dict 键唯一——不会有两个业务参数正向映射到同一请求体
    # 字段，回查自洽，重放与原请求逐字节一致（正向 field_map 后再走同一 schema 校验还原）。
    inverse_map = {value: key for key, value in (connector.field_map or {}).items()}
    params = [
        {"name": inverse_map.get(key, key), "value": _stringify_payload_value(value)}
        for key, value in (call.request_payload or {}).items()
    ]
    data: dict[str, Any] = {
        "connector_id": str(call.connector_id),
        "action_id": str(action.id),
        "async_mode": False,
        "params": params,
    }
    if call.idempotency_key:
        data["idempotency_key"] = call.idempotency_key
    return data


async def retry_connector_call(call_id: uuid.UUID) -> dict[str, Any]:
    """重试一条失败调用，返回回写后的调用记录（序列化 dict）。

    独立会话分三段编排（读 → executor 外呼+就地回写 → 读回），不在同一会话上
    叠加 executor 内部事务，避免跨会话写覆盖。

    Raises:
        ConnectorRetryError: 记录不存在 404 / 非失败状态或无法重建契约 409。
    """
    from src.infra.database import AsyncSessionLocal  # 函数内导入，与 executor 同规便于单测替换

    async with AsyncSessionLocal() as db:
        call = await ConnectorCallRepository(db).get_by_id(call_id)
        if call is None:
            raise ConnectorRetryError(404, "调用不存在")
        if call.status != "failed":
            raise ConnectorRetryError(409, "仅失败状态的调用可重试")
        connector = await ConnectorRepository(db).get_by_id(call.connector_id)
        if connector is None:
            raise ConnectorRetryError(404, "连接器不存在，无法重试")
        action: ConnectorAction | None = None
        if call.action_id is not None:
            action = await ConnectorActionRepository(db).get_by_id(call.action_id)
        elif call.action_code:
            action = await ConnectorActionRepository(db).get_by_code(call.action_code)
        if action is None:
            raise ConnectorRetryError(409, "动作已删除或缺失，无法重建调用，请在流程中重新配置")
        data = _rebuild_node_data(call, connector, action)

    # executor 内部独立会话真实外呼并按 retry_call_id 就地回写本记录（结果可能仍 failed）
    await exec_connector(f"retry:{call_id}", data, {}, retry_call_id=call_id)

    async with AsyncSessionLocal() as db:
        refreshed = await ConnectorCallRepository(db).get_by_id(call_id)
        if refreshed is None:
            raise ConnectorRetryError(404, "调用不存在")
        return ConnectorCallRepository.to_dict(refreshed)


async def replay_denied_connector_call(
    call_id: uuid.UUID,
    user_id: Any = None,
) -> dict[str, Any]:
    """授权被拒调用并重放——upsert grant 后经 executor 原地重跑该记录。

    被拒记录（status=denied）非外呼失败，不走 /retry；此处补上 (workflow, connector,
    action) 授权（max_danger=动作 danger 级，确需级才放行该级）再以 retry_call_id
    重放同一请求（executor 重试路径跳过授权闸，真实外呼后回写 success/failed）。

    Raises:
        ConnectorRetryError: 记录不存在 404 / 非被拒态或无流程归属 409。
    """
    from src.infra.database import AsyncSessionLocal  # 函数内导入，与 executor 同规便于单测替换

    async with AsyncSessionLocal() as db:
        call = await ConnectorCallRepository(db).get_by_id(call_id)
        if call is None:
            raise ConnectorRetryError(404, "调用不存在")
        if call.status != "denied":
            raise ConnectorRetryError(409, "仅被拒状态的调用可授权重放")
        if call.workflow_id is None:
            raise ConnectorRetryError(409, "被拒记录缺少流程归属，无法授权重放")
        connector = await ConnectorRepository(db).get_by_id(call.connector_id)
        if connector is None:
            raise ConnectorRetryError(404, "连接器不存在，无法授权重放")
        action: ConnectorAction | None = None
        if call.action_id is not None:
            action = await ConnectorActionRepository(db).get_by_id(call.action_id)
        elif call.action_code:
            action = await ConnectorActionRepository(db).get_by_code(call.action_code)
        if action is None:
            raise ConnectorRetryError(409, "动作已删除或缺失，无法重建调用，请在流程中重新配置")
        danger = action.danger or "read"
        # 授权上限=动作实际分级（write 授权放行 write；destructive 需同 destructive 上限）
        grant = await ConnectorActionGrantRepository(db).upsert(
            call.workflow_id, call.connector_id, action.code, danger
        )
        await log_audit(
            db,
            user_id=user_id,
            action="connector_action_denied_replay",
            resource="connector_call",
            resource_id=str(call_id),
            detail=(
                f"授权 workflow={call.workflow_id} connector={call.connector_id} "
                f"action={action.code} danger={danger} 后重放被拒调用"
            ),
            status="success",
        )
        await db.commit()
        data = _rebuild_node_data(call, connector, action)
        grant_ref = str(grant.id)

    # executor 内部独立会话真实外呼并按 retry_call_id 就地回写本记录（结果可能仍 failed）
    await exec_connector(f"denied-replay:{call_id}", data, {}, retry_call_id=call_id)

    async with AsyncSessionLocal() as db:
        refreshed = await ConnectorCallRepository(db).get_by_id(call_id)
        if refreshed is None:
            raise ConnectorRetryError(404, "调用不存在")
        result = ConnectorCallRepository.to_dict(refreshed)
        result["grant_id"] = grant_ref
        return result


async def batch_retry_connector_calls(
    call_ids: list[uuid.UUID],
) -> dict[str, Any]:
    """批量重试失败调用——顺序逐条复用 retry_connector_call，单条失败不中断整批。

    输入去重（同 id 只试一次）；逐条结果回传（成功附回写后记录、失败附固定文案），
    汇总 succeeded/failed/total，供失败对账视图呈现"全成败"语义。
    """
    unique_ids = list(dict.fromkeys(call_ids))
    results: list[dict[str, Any]] = []
    succeeded = 0
    for cid in unique_ids:
        try:
            call = await retry_connector_call(cid)
            succeeded += 1
            results.append({"call_id": str(cid), "ok": True, "call": call})
        except ConnectorRetryError as exc:
            results.append({"call_id": str(cid), "ok": False, "error": exc.detail})
        except Exception:
            logger.exception("批量重试调用失败: %s", cid)
            results.append({"call_id": str(cid), "ok": False, "error": "重试过程异常"})
    return {
        "results": results,
        "succeeded": succeeded,
        "failed": len(results) - succeeded,
        "total": len(results),
    }
