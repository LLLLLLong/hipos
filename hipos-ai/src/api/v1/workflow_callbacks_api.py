"""远程回调入口 —— connector 等待回调节点的公开回调端点。

不带登录态：调用方持有节点下发的 callback_token，token 哈希与数据库记录比对。
"""

import hashlib
import json
import secrets
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.crud.workflow_callback_repository import WorkflowCallbackRepository
from src.infra.database import get_db
from src.schemas.workflow_callback import WorkflowCallbackRequest
from src.services.workflow_runtime_service import expire_callback, resume_callback_execution

router = APIRouter(prefix="/workflow-callbacks", tags=["workflow-callbacks"])

_MAX_PAYLOAD_BYTES = 256 * 1024


@router.post("/{callback_id}")
async def receive_callback(
    callback_id: uuid.UUID,
    data: WorkflowCallbackRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """[POST /api/v1/workflow-callbacks/{id}] 外部系统回调 connector 等待节点。"""
    repo = WorkflowCallbackRepository(db)
    cb = await repo.get_by_id(callback_id)
    if cb is None:
        raise HTTPException(status_code=404, detail="回调不存在")
    if cb.status in ("resuming", "resumed", "failed", "timeout"):
        return {"callback_id": str(callback_id), "status": cb.status}

    actual = hashlib.sha256(data.callback_token.encode("utf-8")).hexdigest()
    if not secrets.compare_digest(cb.token_hash, actual):
        raise HTTPException(status_code=403, detail="回调 token 无效")
    if cb.expires_at < datetime.now():
        await expire_callback(callback_id)
        raise HTTPException(status_code=410, detail="回调已过期")

    try:
        size = len(json.dumps(data.result, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="回调结果无法序列化") from None
    if size > _MAX_PAYLOAD_BYTES:
        raise HTTPException(status_code=413, detail="回调结果过大")

    received = await repo.mark_received(callback_id, data.result, data.status)
    if not received:
        current = await repo.get_by_id(callback_id)
        return {
            "callback_id": str(callback_id),
            "status": current.status if current else "ignored",
        }

    result = await resume_callback_execution(callback_id, data.result, data.status)
    return {"callback_id": str(callback_id), **result}
