"""CollectionAccessRepository —— collection_access 关联表数据访问层。

管理视角 =「集合授权给哪些外部凭证」；检索视角 =「主体可检索哪些集合」。
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.collection_access import CollectionAccess


class CollectionAccessRepository:
    """集合授权 CRUD —— 按集合或按外部主体查询、覆盖式替换集合授权集。"""

    def __init__(self, db: AsyncSession) -> None:
        """初始化授权仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_collection_ids(
        self, principal_kind: str, principal_id: uuid.UUID
    ) -> list[uuid.UUID]:
        """返回某外部主体被授权的全部集合 ID（检索白名单来源）。

        Args:
            principal_kind: 主体类型，api_key | agent_sa。
            principal_id: 凭证 ID。

        Returns:
            被授权集合 ID 列表。
        """
        result = await self.db.execute(
            select(CollectionAccess.collection_id).where(
                CollectionAccess.principal_kind == principal_kind,
                CollectionAccess.principal_id == principal_id,
            )
        )
        return list(result.scalars().all())

    async def list_for_collection(
        self, collection_id: uuid.UUID
    ) -> list[CollectionAccess]:
        """返回某集合已授权的全部主体行（授权面板读侧）。

        Args:
            collection_id: 集合 UUID。

        Returns:
            该集合的授权行列表。
        """
        result = await self.db.execute(
            select(CollectionAccess)
            .where(CollectionAccess.collection_id == collection_id)
            .order_by(CollectionAccess.principal_kind, CollectionAccess.principal_id)
        )
        return list(result.scalars().all())

    async def replace_for_collection(
        self,
        collection_id: uuid.UUID,
        grants: Sequence[tuple[str, uuid.UUID]],
    ) -> list[CollectionAccess]:
        """覆盖式替换集合授权集（幂等：先清空再写入，勾选 UI 天然适用）。

        Args:
            collection_id: 集合 UUID。
            grants: [(principal_kind, principal_id)] 目标授权列表。

        Returns:
            写入后的授权行列表。
        """
        await self.db.execute(
            delete(CollectionAccess).where(
                CollectionAccess.collection_id == collection_id
            ).execution_options(synchronize_session=False)
        )
        rows: list[CollectionAccess] = []
        for kind, pid in grants:
            row = CollectionAccess(
                collection_id=collection_id, principal_kind=kind, principal_id=pid
            )
            self.db.add(row)
            rows.append(row)
        await self.db.flush()
        return rows
