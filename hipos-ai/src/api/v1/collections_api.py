"""知识库集合 API —— 文档分组管理。

GET    /api/v1/collections        → 集合列表
POST   /api/v1/collections        → 创建集合
PUT    /api/v1/collections/{id}   → 更新集合
DELETE /api/v1/collections/{id}   → 删除集合（文档置为未分组）
"""

import uuid
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, require_permission
from src.infra.database import get_db
from src.models.collection import Collection
from src.models.document import Document
from src.models.user import User
from src.schemas.collection import CollectionCreate, CollectionUpdate

router = APIRouter(prefix="/collections", tags=["collections"])
_AUTH = Depends(get_current_user)


def _not_found(identifier: str) -> NoReturn:
    """抛出集合不存在的 404 异常（统一 404 入口）。"""
    raise HTTPException(status_code=404, detail=f"集合 '{identifier}' 不存在")


async def _get_collection(
    db: AsyncSession, collection_id: uuid.UUID
) -> Collection | None:
    """按 ID 查询集合。"""
    return await db.get(Collection, collection_id)


async def _get_by_name(db: AsyncSession, name: str) -> Collection | None:
    """按名称查询集合（名称唯一）。"""
    r = await db.execute(select(Collection).where(Collection.name == name))
    return r.scalar_one_or_none()


def _collection_to_dict(c: Collection) -> dict[str, Any]:
    """将 Collection ORM 实例转换为 API 响应字典。"""
    return {
        "id": str(c.id),
        "name": c.name or "",
        "description": c.description or "",
        "is_active": bool(c.is_active),
        "created_at": c.created_at.isoformat() if c.created_at else "",
        "updated_at": c.updated_at.isoformat() if c.updated_at else "",
    }


async def _delete_collection(db: AsyncSession, collection_id: uuid.UUID) -> bool:
    """硬删除集合（文档的 collection_id 置空，保持未分组）。"""
    collection = await _get_collection(db, collection_id)
    if not collection:
        return False
    # 显式把集合下文档置为未分组（不依赖 DB 外键 SET NULL，显式更新更稳）
    await db.execute(
        update(Document)
        .where(Document.collection_id == collection_id)
        .values(collection_id=None)
        .execution_options(synchronize_session=False)
    )
    await db.delete(collection)
    await db.flush()
    return True


@router.get("")
async def list_collections(
    db: AsyncSession = Depends(get_db), _user: User = _AUTH,
) -> dict[str, Any]:
    """GET /api/v1/collections — 集合列表（按创建时间升序），每项含未删除文档数 doc_count。"""
    result = await db.execute(
        select(Collection)
        .where(Collection.is_active.is_(True))
        .order_by(Collection.created_at)
    )
    collections = list(result.scalars().all())
    # 单条 group by 聚合各集合文档数，避免 N+1
    rows = (await db.execute(
        select(Document.collection_id, func.count(Document.id))
        .where(Document.collection_id.isnot(None), Document.is_deleted.is_(False))
        .group_by(Document.collection_id)
    )).all()
    count_map: dict[uuid.UUID, int] = {r[0]: r[1] for r in rows}
    items = [{**_collection_to_dict(c), "doc_count": count_map.get(c.id, 0)} for c in collections]
    return {"items": items, "total": len(items)}


@router.post("", status_code=201)
async def create_collection(
    data: CollectionCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """POST /api/v1/collections — 创建集合（名称唯一）。"""
    if await _get_by_name(db, data.name):
        raise HTTPException(status_code=409, detail="集合名称已存在")
    collection = Collection(name=data.name, description=data.description)
    db.add(collection)
    await db.flush()
    return _collection_to_dict(collection)


@router.put("/{collection_id}")
async def update_collection(
    collection_id: uuid.UUID,
    data: CollectionUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """PUT /api/v1/collections/{id} — 更新集合（名称唯一，改名时检查冲突）。"""
    if data.name is not None:
        existing = await _get_by_name(db, data.name)
        if existing and existing.id != collection_id:
            raise HTTPException(status_code=409, detail="集合名称已存在")
    collection = await _get_collection(db, collection_id)
    if not collection:
        _not_found(str(collection_id))
    updates = {"name": data.name, "description": data.description, "is_active": data.is_active}
    for key, value in updates.items():
        if value is not None:
            setattr(collection, key, value)
    await db.flush()
    return _collection_to_dict(collection)


@router.delete("/{collection_id}")
async def delete_collection(
    collection_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_permission("document", "write")),
) -> dict[str, Any]:
    """DELETE /api/v1/collections/{id} — 删除集合（文档 collection_id 置空，回到未分组）。"""
    if not await _delete_collection(db, collection_id):
        _not_found(str(collection_id))
    return {"deleted": True, "id": str(collection_id)}
