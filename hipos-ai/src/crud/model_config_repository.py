"""ModelConfigRepository —— 模型配置与网关路由数据访问层。"""

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.model_config import GatewayConfig, ModelConfig


class ModelConfigRepository:
    """模型配置仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化模型配置仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    # ── 模型 CRUD ────────────────────────────────────────

    async def list_all(self) -> list[ModelConfig]:
        """列出所有模型配置，内置模型优先，同优先级按编号升序。

        Returns:
            ModelConfig 列表。
        """
        result = await self.db.execute(
            select(ModelConfig)
            .order_by(ModelConfig.is_builtin.desc(), ModelConfig.priority.asc())
        )
        return list(result.scalars().all())

    async def get_by_model_id(self, model_id: str) -> ModelConfig | None:
        """按 model_id 查询单个模型配置。

        Args:
            model_id: 模型唯一标识。

        Returns:
            ModelConfig 实例，不存在返回 None。
        """
        result = await self.db.execute(
            select(ModelConfig).where(ModelConfig.model_id == model_id)
        )
        return result.scalar_one_or_none()

    async def add(self, data: dict[str, Any]) -> ModelConfig:
        """新增模型配置。

        Args:
            data: 包含模型配置字段的字典。

        Returns:
            持久化后的 ModelConfig 实例。
        """
        data = dict(data)
        if "id" in data and "model_id" not in data:
            data["model_id"] = data.pop("id")  # API 层字段是 id，ORM 列是 model_id
        if not data.get("code"):
            data["code"] = f"MDL-{uuid.uuid4().hex[:4].upper()}"
        cfg = ModelConfig(**data)
        self.db.add(cfg)
        await self.db.flush()
        return cfg

    async def update(self, model_id: str, data: dict[str, Any]) -> ModelConfig | None:
        """更新模型配置（仅更新传入的非 None 字段）。

        Args:
            model_id: 模型唯一标识。
            data: 待更新的字段字典。

        Returns:
            更新后的 ModelConfig 实例，不存在返回 None。
        """
        cfg = await self.get_by_model_id(model_id)
        if not cfg:
            return None
        for key, value in data.items():
            if hasattr(cfg, key) and value is not None:
                setattr(cfg, key, value)
        await self.db.flush()
        return cfg

    async def delete(self, model_id: str) -> bool:
        """硬删除模型配置。

        Args:
            model_id: 模型唯一标识。

        Returns:
            True 表示删除成功，False 表示不存在。
        """
        cfg = await self.get_by_model_id(model_id)
        if not cfg:
            return False
        await self.db.delete(cfg)
        await self.db.flush()
        return True

    async def seed_builtin(self, model_id: str, name: str, provider: str,
                           pricing: str = "", context_window: int = 0) -> None:
        """种子数据写入：仅当 model_id 不存在时插入内置模型配置。

        Args:
            model_id: 模型唯一标识。
            name: 模型显示名称。
            provider: 模型提供方。
            pricing: 定价信息。
            context_window: 上下文窗口大小。
        """
        existing = await self.get_by_model_id(model_id)
        if existing:
            return
        await self.add({
            "model_id": model_id,
            "name": name,
            "provider": provider,
            "is_builtin": True,
            "is_active": True,
            "pricing": pricing,
            "context_window": context_window,
        })

    # ── 网关配置 ─────────────────────────────────────────

    async def get_gateway_config(self) -> GatewayConfig:
        """获取网关配置（单例，id=1），不存在则自动创建。

        Returns:
            GatewayConfig 实例。
        """
        result = await self.db.execute(select(GatewayConfig).where(GatewayConfig.id == 1))
        cfg = result.scalar_one_or_none()
        if cfg is None:
            cfg = GatewayConfig(id=1)
            self.db.add(cfg)
            try:
                await self.db.flush()
            except Exception:
                await self.db.rollback()
                result = await self.db.execute(select(GatewayConfig).where(GatewayConfig.id == 1))
                cfg = result.scalar_one_or_none()
                if cfg is None:
                    raise
        return cfg

    async def save_gateway_config(self, **kwargs: Any) -> GatewayConfig:
        """保存网关配置（仅更新传入的非 None 字段）。

        Args:
            **kwargs: 网关配置字段键值对。

        Returns:
            更新后的 GatewayConfig 实例。
        """
        cfg = await self.get_gateway_config()
        for key, value in kwargs.items():
            if hasattr(cfg, key) and value is not None:
                setattr(cfg, key, value)
        await self.db.flush()
        return cfg
