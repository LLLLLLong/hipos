"""流程 Webhook 触发入口 —— 复用系统统一认证链（Service Account Bearer token）。

POST /api/v1/webhook-trigger/{path} → 认证通过后，以回调 body 为 inputs 执行流程
进站 at-least-once：同一逻辑事件重复投递（client 幂等键 > 规范化请求体 hash）
只消费一次——新键触发一次流程；后到者幂等返回原触发结果并在响应头标
X-Dedup-Replay: true，不再二次触发。
"""
import logging
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.core.redact import redact_steps
from src.infra.database import get_db
from src.models.user import User
from src.services.webhook_delivery_service import (
    consume_webhook_once,
    derive_delivery_key,
)
from src.services.workflow_runtime_service import run_and_record
from src.services.workflow_trigger_service import find_webhook_workflow

router = APIRouter(prefix="/webhook-trigger", tags=["webhook-trigger"])
_AUTH = Depends(get_current_user)
logger = logging.getLogger(__name__)


def _not_found(path: str) -> NoReturn:
    """抛出 404 异常，提示该回调路径未绑定 webhook 流程。"""
    raise HTTPException(status_code=404, detail=f"Webhook 路径 '{path}' 不存在")


@router.post("/{path:path}")
async def webhook_trigger(
    path: str,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """[POST /api/v1/webhook-trigger/{path}] 外部回调入口：认证通过后执行流程。

    由 get_current_user 统一认证（JWT / API Key / Service Account）；流程不存在返回
    404。去重消费：同 (流程, 去重键) 重复投递不二次触发，幂等返回原触发结果，
    重放时响应头 X-Dedup-Replay=true；流程不存在返回 404；执行结果统一落执行记录。
    """
    wf = await find_webhook_workflow(db, path)
    if wf is None:
        _not_found(path)
    assert wf is not None  # 上述 NoReturn 收窄辅助

    try:
        body = await request.json()
    except Exception:
        body = {}
    inputs = body if isinstance(body, dict) else {"payload": body}
    dedup_key, key_source = derive_delivery_key(request.headers, inputs)

    async def _run() -> dict[str, Any]:
        result = await run_and_record(wf, inputs, user_id=_user.id, source_type="webhook")
        return {"workflow_id": str(wf.id), **redact_steps(result)}

    payload, replayed = await consume_webhook_once(db, wf, dedup_key, key_source, _run)
    if replayed:
        response.headers["X-Dedup-Replay"] = "true"
    return payload
