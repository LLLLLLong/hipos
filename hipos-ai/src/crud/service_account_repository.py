"""ServiceAccountRepository —— Agent 服务账户数据访问层。"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.service_account import AgentServiceAccount


class ServiceAccountRepository:
    """Agent 服务账户数据访问仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化服务账户仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_by_owner(self, owner_id: uuid.UUID) -> list[AgentServiceAccount]:
        """列出当前用户所有活跃服务账户（不含密钥原文）。

        Args:
            owner_id: 归属用户 UUID。

        Returns:
            活跃服务账户列表。
        """
        result = await self.db.execute(
            select(AgentServiceAccount).where(
                AgentServiceAccount.owner_id == owner_id,
                AgentServiceAccount.is_active.is_(True),
            )
        )
        return list(result.scalars().all())

    async def get_by_id(self, account_id: uuid.UUID) -> AgentServiceAccount | None:
        """按 ID 查询服务账户，不存在返回 None。"""
        return await self.db.get(AgentServiceAccount, account_id)

    async def create(
        self,
        owner_id: uuid.UUID,
        name: str,
        api_key_hash: str,
        key_prefix: str,
        scopes: str,
        description: str | None,
    ) -> AgentServiceAccount:
        """创建服务账户（密钥原文与哈希由调用方生成）。

        Args:
            owner_id: 归属用户 UUID。
            name: 账户名称。
            api_key_hash: 密钥 SHA-256 哈希。
            key_prefix: 用于展示的前缀。
            scopes: 权限范围（逗号分隔）。
            description: 描述。

        Returns:
            持久化后的 AgentServiceAccount 实例。
        """
        account = AgentServiceAccount(
            owner_id=owner_id,
            name=name,
            api_key_hash=api_key_hash,
            key_prefix=key_prefix,
            scopes=scopes,
            description=description,
        )
        self.db.add(account)
        await self.db.flush()
        return account

    async def revoke(self, account: AgentServiceAccount) -> None:
        """吊销服务账户 —— 软删除并立即提交，避免吊销后短暂仍可用。

        Args:
            account: 待吊销的服务账户实例。
        """
        account.is_active = False
        await self.db.commit()

    async def update_scopes(self, account: AgentServiceAccount, scopes: str) -> AgentServiceAccount:
        """更新服务账户权限范围（scope 可编辑，密钥不变）。

        Args:
            account: 目标服务账户实例。
            scopes: 新权限范围（逗号分隔），越权面由 API 层 _resolve_scopes 把关。

        Returns:
            更新后的服务账户实例。
        """
        account.scopes = scopes
        await self.db.commit()
        return account
