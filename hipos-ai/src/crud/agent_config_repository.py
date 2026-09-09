"""AgentConfigRepository —— Agent 定义 DB 仓库。"""

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.codegen import generate_biz_code
from src.models.agent_config import AgentConfig


class AgentConfigRepository:
    """Agent 配置仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化 Agent 配置仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_all(self, keyword: str = "", page: int = 1,
                       page_size: int = 20) -> tuple[list[AgentConfig], int]:
        """分页列出激活的 Agent 配置并按优先级排序，返回 (items, total)。

        keyword 非空时按名称/编号/描述/模型任一模糊过滤；ilike 对 NULL 列自然不命中。
        count 用带过滤的 subquery，保证 keyword 过滤下 total 仍为命中全量。
        """
        stmt = select(AgentConfig).where(AgentConfig.is_active.is_(True))
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(or_(
                AgentConfig.name.ilike(like),
                AgentConfig.code.ilike(like),
                AgentConfig.description.ilike(like),
                AgentConfig.model.ilike(like),
            ))
        stmt = stmt.order_by(AgentConfig.priority)
        total = (await self.db.execute(
            select(func.count()).select_from(stmt.subquery())
        )).scalar() or 0
        items = list((await self.db.execute(
            stmt.offset((page - 1) * page_size).limit(page_size)
        )).scalars().all())
        return items, total

    async def get_by_agent_id(self, agent_id: str) -> AgentConfig | None:
        """按 agent_id 查询单个 Agent 配置。

        Args:
            agent_id: Agent 唯一标识。

        Returns:
            AgentConfig 实例，不存在返回 None。
        """
        result = await self.db.execute(
            select(AgentConfig).where(AgentConfig.agent_id == agent_id)
        )
        return result.scalar_one_or_none()

    async def create(self, data: dict[str, Any]) -> AgentConfig:
        """创建新 Agent 配置。

        Args:
            data: 包含 AgentConfig 字段的字典。

        Returns:
            持久化后的 AgentConfig 实例。
        """
        data = dict(data)
        if not data.get("code"):
            data["code"] = generate_biz_code("AGT")
        ac = AgentConfig(**data)
        self.db.add(ac)
        await self.db.flush()
        return ac

    async def update(self, agent_id: str, data: dict[str, Any]) -> AgentConfig | None:
        """更新 Agent 配置（仅更新传入的非 None 字段）。

        Args:
            agent_id: Agent 唯一标识。
            data: 待更新的字段字典。

        Returns:
            更新后的 AgentConfig 实例，不存在返回 None。
        """
        ac = await self.get_by_agent_id(agent_id)
        if not ac:
            return None
        for k, v in data.items():
            if hasattr(ac, k) and v is not None:
                setattr(ac, k, v)
        await self.db.flush()
        return ac

    async def delete(self, agent_id: str) -> bool:
        """硬删除 Agent 配置（内置 Agent 不允许删除）。

        Args:
            agent_id: Agent 唯一标识。

        Returns:
            True 表示删除成功，False 表示不存在或为内置。
        """
        ac = await self.get_by_agent_id(agent_id)
        if not ac or ac.is_builtin:
            return False
        await self.db.delete(ac)
        await self.db.flush()
        return True

    async def seed_builtin(self, agent_id: str, name: str, icon: str,
                           description: str, tools: list[str], model: str,
                           gradient: str) -> None:
        """种子数据写入：仅当 agent_id 不存在时插入内置 Agent 配置。

        Args:
            agent_id: Agent 唯一标识。
            name: Agent 显示名称。
            icon: Agent 图标。
            description: Agent 描述。
            tools: 工具列表。
            model: 默认模型。
            gradient: 渐变色。
        """
        existing = await self.get_by_agent_id(agent_id)
        if existing:
            return
        await self.create({
            "agent_id": agent_id, "code": f"AGT-{agent_id.upper()}",
            "name": name, "icon": icon,
            "description": description, "tools": tools, "model": model,
            "gradient": gradient, "is_builtin": True, "is_active": True,
        })
