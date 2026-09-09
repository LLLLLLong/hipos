"""知识库集合检索授权 API —— 集合授权给哪些外部凭证可检索。

GET  /api/v1/collections/{collection_id}/access  → 已授权外部主体列表
PUT  /api/v1/collections/{collection_id}/access  → 覆盖式设置授权外部主体
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, require_permission
from src.crud.collection_access_repository import CollectionAccessRepository
from src.infra.database import get_db
from src.models.api_key import ApiKey
from src.models.collection import Collection
from src.models.service_account import AgentServiceAccount
from src.models.user import User
from src.schemas.collection import CollectionAccessUpdate

router = APIRouter(prefix="/collections", tags=["collections"])
_AUTH = Depends(get_current_user)

# principal_kind → 对应主表（存在性校验用；principal_id 无外键，多态指向两表主键）
_PRINCIPAL_MODELS: dict[str, Any] = {
    "api_key": ApiKey,
    "agent_sa": AgentServiceAccount,
}


async def _get_collection_or_404(db: AsyncSession, collection_id: uuid.UUID) -> Collection:
    """按 ID 查集合，不存在抛 404。"""
    collection = await db.get(Collection, collection_id)
    if not collection:
        raise HTTPException(status_code=404, detail="集合不存在")
    return collection


def _access_to_dict(row: Any) -> dict[str, str]:
    """授权行 → API 响应项（principal_id 转字符串，UI 与候选列表按 id 关联）。"""
    return {"principal_kind": row.principal_kind, "principal_id": str(row.principal_id)}


@router.get("/{collection_id}/access")
async def list_collection_access(
    collection_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/collections/{id}/access — 列出该集合已授权的外部主体。"""
    await _get_collection_or_404(db, collection_id)
    rows = await CollectionAccessRepository(db).list_for_collection(collection_id)
    items = [_access_to_dict(r) for r in rows]
    return {"items": items, "total": len(items)}


@router.put("/{collection_id}/access")
async def replace_collection_access(
    collection_id: uuid.UUID,
    data: CollectionAccessUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """PUT /api/v1/collections/{id}/access — 覆盖式设置集合授权（幂等，勾选 UI 天然适用）。

    每个 principal 须存在于对应主表，否则 400。
    """
    await _get_collection_or_404(db, collection_id)
    grants = [(g.principal_kind, g.principal_id) for g in data.items]
    for kind, pid in grants:
        principal = await db.get(_PRINCIPAL_MODELS[kind], pid)
        if not principal:
            raise HTTPException(status_code=400, detail=f"授权主体不存在: {kind}:{pid}")
    rows = await CollectionAccessRepository(db).replace_for_collection(collection_id, grants)
    items = [_access_to_dict(r) for r in rows]
    return {"items": items, "total": len(items)}
