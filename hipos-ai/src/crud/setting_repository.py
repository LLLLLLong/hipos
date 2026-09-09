"""SettingRepository —— 系统设置数据访问层（单行 id=1 幂等读写）。"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.system_config import SystemConfig


class SettingRepository:
    """系统设置数据访问仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化系统设置仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def get_or_create(self) -> SystemConfig:
        """获取系统配置单行（id=1），不存在时自动创建。

        并发创建时主键冲突，回滚后重查已存在行返回，保证幂等。

        Returns:
            SystemConfig 实例。
        """
        result = await self.db.execute(select(SystemConfig).where(SystemConfig.id == 1))
        config = result.scalar_one_or_none()
        if config is not None:
            return config
        config = SystemConfig(id=1)
        self.db.add(config)
        try:
            await self.db.flush()
        except Exception:
            await self.db.rollback()
            config = (
                await self.db.execute(select(SystemConfig).where(SystemConfig.id == 1))
            ).scalar_one()
        return config

    async def update(self, config: SystemConfig, data: dict[str, Any]) -> SystemConfig:
        """按传入字段更新系统配置（仅应用非空且存在的字段）并 flush。

        Args:
            config: 现有 SystemConfig 实例。
            data: 待应用的字段字典（已 exclude_none）。

        Returns:
            更新后的 SystemConfig 实例。
        """
        for key, value in data.items():
            if hasattr(config, key) and value is not None:
                setattr(config, key, value)
        await self.db.flush()
        return config
