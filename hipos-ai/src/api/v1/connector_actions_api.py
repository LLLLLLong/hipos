"""连接器业务动作管理 API —— 动作目录（语义化调用，替裸拼 REST）+ 流程动作授权。

GET    /api/v1/connectors/{connector_id}/actions  → 该连接器的动作清单
POST   /api/v1/connectors/{connector_id}/actions  → 建动作（code 冲突 409）
PUT    /api/v1/connectors/actions/{action_id}     → 更新动作
         （字面量 actions 段，不与连接器 id 路由冲突）
DELETE /api/v1/connectors/actions/{action_id}     → 删除动作（存量调用 action_id 置 NULL）
GET    /api/v1/connectors/actions/{action_id}/grants  → 该动作的流程授权清单
POST   /api/v1/connectors/actions/{action_id}/grants  → upsert 一条流程授权（workflow+危险级）
DELETE /api/v1/connectors/grants/{grant_id}           → 撤销一条流程授权
"""

import uuid
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, require_permission
from src.core.audit import log_audit
from src.crud.connector_action_repository import ConnectorActionRepository
from src.crud.connector_grant_repository import ConnectorActionGrantRepository
from src.crud.connector_repository import ConnectorRepository
from src.infra.database import get_db
from src.models.connector import ConnectorAction
from src.models.user import User
from src.models.workflow import Workflow
from src.schemas.connector import (
    ConnectorActionCreate,
    ConnectorActionUpdate,
    ConnectorGrantCreate,
)

router = APIRouter(prefix="/connectors", tags=["connector-actions"])
_AUTH = Depends(get_current_user)


def _not_found() -> NoReturn:
    """统一 404：动作不存在。"""
    raise HTTPException(status_code=404, detail="动作不存在")


@router.get("/{connector_id}/actions")
async def list_connector_actions(
    connector_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/connectors/{connector_id}/actions — 该连接器的动作清单（含契约字段）。"""
    if not await ConnectorRepository(db).get_by_id(connector_id):
        raise HTTPException(status_code=404, detail="连接器不存在")
    repo = ConnectorActionRepository(db)
    items = await repo.list_by_connector(connector_id)
    return {"items": [repo.to_dict(a) for a in items], "total": len(items)}


@router.post("/{connector_id}/actions", status_code=201)
async def create_connector_action(
    connector_id: uuid.UUID,
    data: ConnectorActionCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /connectors/{connector_id}/actions — 建动作（code 全局唯一，冲突 409）。"""
    if not await ConnectorRepository(db).get_by_id(connector_id):
        raise HTTPException(status_code=404, detail="连接器不存在")
    repo = ConnectorActionRepository(db)
    if await repo.get_by_code(data.code):
        raise HTTPException(status_code=409, detail=f"动作 code '{data.code}' 已存在")
    action = await repo.create(connector_id, data.model_dump())
    await log_audit(
        db,
        user_id=user.id,
        action="connector_action_create",
        resource="connector_action",
        resource_id=str(action.id),
        detail=f"创建动作 {data.code}",
    )
    return repo.to_dict(action)


@router.put("/actions/{action_id}")
async def update_connector_action(
    action_id: uuid.UUID,
    data: ConnectorActionUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """PUT /connectors/actions/{action_id} — 更新动作（非空字段；code 冲突 409）。"""
    repo = ConnectorActionRepository(db)
    action = await repo.get_by_id(action_id)
    if not action:
        _not_found()
    payload = data.model_dump(exclude_unset=True)
    if payload.get("code"):
        existing = await repo.get_by_code(payload["code"])
        if existing and existing.id != action_id:
            raise HTTPException(status_code=409, detail=f"动作 code '{payload['code']}' 已存在")
    updated = await repo.update(action_id, payload)
    if updated is None:
        _not_found()
    await log_audit(
        db,
        user_id=user.id,
        action="connector_action_update",
        resource="connector_action",
        resource_id=str(action_id),
        detail=f"更新动作 {updated.code}",
    )
    return repo.to_dict(updated)


@router.delete("/actions/{action_id}")
async def delete_connector_action(
    action_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """DELETE /connectors/actions/{action_id} — 删除动作（存量调用 action_id 置 NULL）。"""
    repo = ConnectorActionRepository(db)
    if not await repo.get_by_id(action_id):
        _not_found()
    await repo.delete(action_id)
    await log_audit(
        db,
        user_id=user.id,
        action="connector_action_delete",
        resource="connector_action",
        resource_id=str(action_id),
        detail="删除动作",
    )
    return {"deleted": True, "id": str(action_id)}


async def _load_action_with_connector(
    action_id: uuid.UUID,
    db: AsyncSession,
) -> ConnectorAction:
    """按 ID 查动作，不存在抛统一 404；返回动作 ORM 行（含 connector_id/code）。"""
    action = await ConnectorActionRepository(db).get_by_id(action_id)
    if not action:
        _not_found()
    return action


@router.get("/actions/{action_id}/grants")
async def list_action_grants(
    action_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /connectors/actions/{action_id}/grants — 该动作的全部流程授权（含流程名）。

    授权视图：动作管理弹窗按动作展示已放行流程与危险级上限（read/write/destructive）。
    """
    action = await _load_action_with_connector(action_id, db)
    rows = await ConnectorActionGrantRepository(db).list_by_action(
        action.connector_id, action.code or ""
    )
    items = [ConnectorActionGrantRepository.to_dict(g, wf_name) for g, wf_name in rows]
    return {"items": items, "total": len(items)}


@router.post("/actions/{action_id}/grants")
async def create_action_grant(
    action_id: uuid.UUID,
    data: ConnectorGrantCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """POST /connectors/actions/{action_id}/grants — upsert 一条流程授权。

    同 (workflow, connector, action_code) 幂等：已存在则刷新 max_danger（授权降级/升级），
    不存在则新建；流程不存在 404。max_danger 语义：≥ 动作 danger 才放行
    （write 上限放行 write；destructive 需上限同为 destructive）。
    """
    action = await _load_action_with_connector(action_id, db)
    wf_exists = (
        await db.execute(select(Workflow.id).where(Workflow.id == data.workflow_id))
    ).first()
    if wf_exists is None:
        raise HTTPException(status_code=404, detail="流程不存在")
    repo = ConnectorActionGrantRepository(db)
    grant = await repo.upsert(
        data.workflow_id, action.connector_id, action.code or "", data.max_danger
    )
    await log_audit(
        db,
        user_id=user.id,
        action="connector_action_grant_create",
        resource="connector_action",
        resource_id=str(action_id),
        detail=(f"授权流程={data.workflow_id} 动作={action.code} max_danger={data.max_danger}"),
    )
    await db.commit()
    return ConnectorActionGrantRepository.to_dict(grant)


@router.delete("/grants/{grant_id}")
async def delete_action_grant(
    grant_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("connector", "write")),
) -> dict[str, Any]:
    """DELETE /connectors/grants/{grant_id} — 撤销一条流程授权（回退默认只读）。"""
    repo = ConnectorActionGrantRepository(db)
    grant = await repo.get_by_id(grant_id)
    if not grant:
        raise HTTPException(status_code=404, detail="授权不存在")
    action_code = grant.action_code or ""
    workflow_id = grant.workflow_id
    await repo.delete(grant_id)
    await log_audit(
        db,
        user_id=user.id,
        action="connector_action_grant_delete",
        resource="connector_action_grant",
        resource_id=str(grant_id),
        detail=f"撤销授权 workflow={workflow_id} action={action_code}",
    )
    await db.commit()
    return {"deleted": True, "id": str(grant_id)}
