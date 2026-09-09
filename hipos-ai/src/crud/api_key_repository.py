"""ApiKeyRepository —— API Key 数据访问层。"""

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.api_key import ApiKey


class ApiKeyRepository:
    """API Key 数据访问仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化 API Key 仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_by_user(self, user_id: uuid.UUID) -> list[ApiKey]:
        """列出当前用户所有活跃 API Key（不含密钥原文）。

        Args:
            user_id: 所属用户 UUID。

        Returns:
            活跃 API Key 列表。
        """
        result = await self.db.execute(
            select(ApiKey).where(
                ApiKey.user_id == user_id, ApiKey.is_active.is_(True)
            )
        )
        return list(result.scalars().all())

    async def get_by_id(self, key_id: uuid.UUID) -> ApiKey | None:
        """按 ID 查询 API Key，不存在返回 None。"""
        return await self.db.get(ApiKey, key_id)

    async def create(
        self,
        user_id: uuid.UUID,
        name: str,
        key_hash: str,
        key_prefix: str,
        scopes: str,
        expires_at: datetime | None,
    ) -> ApiKey:
        """创建 API Key（密钥原文与哈希由调用方生成）。

        Args:
            user_id: 所属用户 UUID。
            name: Key 名称。
            key_hash: 密钥 SHA-256 哈希。
            key_prefix: 用于展示的前缀。
            scopes: 权限范围（逗号分隔）。
            expires_at: 过期时间（可空）。

        Returns:
            持久化后的 ApiKey 实例。
        """
        api_key = ApiKey(
            id=uuid.uuid4(),
            user_id=user_id,
            name=name,
            key_hash=key_hash,
            key_prefix=key_prefix,
            scopes=scopes,
            expires_at=expires_at,
        )
        self.db.add(api_key)
        await self.db.flush()
        return api_key

    async def revoke(self, api_key: ApiKey) -> None:
        """吊销 API Key —— 软删除并立即提交，避免吊销后短暂仍可用。

        Args:
            api_key: 待吊销的 ApiKey 实例。
        """
        api_key.is_active = False
        await self.db.commit()

    async def update_scopes(self, api_key: ApiKey, scopes: str) -> ApiKey:
        """更新 API Key 权限范围（scope 可编辑，密钥不变）。

        Args:
            api_key: 目标 ApiKey 实例。
            scopes: 新权限范围（逗号分隔），合法性由 API 层 validate_scopes 把关。

        Returns:
            更新后的 ApiKey 实例。
        """
        api_key.scopes = scopes
        await self.db.commit()
        return api_key
