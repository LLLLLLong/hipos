"""PromptRepository —— 提示词模板 DB 仓库。"""

from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.codegen import generate_biz_code
from src.models.prompt_template import PromptTemplate


class PromptRepository:
    """提示词仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化提示词仓库。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_all(self, keyword: str = "", prompt_type: str | None = None,
                       page: int | None = None,
                       page_size: int | None = None) -> tuple[list[PromptTemplate], int]:
        """列出提示词模板（含禁用），按名称排序；keyword/类型过滤，分页可选。

        keyword 非空时按名称/编号/描述任一模糊匹配（ilike 对 NULL 描述列自然不命中，
        无需单独处理）；prompt_type 非 None 时叠加类型过滤。page/page_size 同传才
        offset/limit 分页，否则返回过滤全量。total 恒为带全部过滤条件的命中总数
        （不受分页截断），供响应 total / total_pages。

        Args:
            keyword: 可选搜索词（名称/描述模糊），为空则不过滤。
            prompt_type: 可选类型过滤，None 不过滤。
            page: 页码（1 起），与 page_size 同传才分页。
            page_size: 每页条数，与 page 同传才分页。

        Returns:
            tuple: (items, total)，items 为当页或全量 PromptTemplate 列表，total 为过滤命中总数。
        """
        stmt = select(PromptTemplate).order_by(PromptTemplate.name)
        if prompt_type is not None:
            stmt = stmt.where(PromptTemplate.type == prompt_type)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(or_(
                PromptTemplate.name.ilike(like),
                PromptTemplate.code.ilike(like),
                PromptTemplate.description.ilike(like),
            ))
        total = (await self.db.execute(
            select(func.count()).select_from(stmt.subquery())
        )).scalar() or 0
        if page is not None and page_size is not None:
            stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        items = list((await self.db.execute(stmt)).scalars().all())
        return items, total

    async def get_by_name(self, name: str) -> PromptTemplate | None:
        """按名称查询单个提示词模板。

        Args:
            name: 模板名称。

        Returns:
            PromptTemplate 实例，不存在返回 None。
        """
        result = await self.db.execute(
            select(PromptTemplate).where(PromptTemplate.name == name)
        )
        return result.scalar_one_or_none()

    async def create(self, data: dict[str, Any]) -> PromptTemplate:
        """创建新提示词模板。

        Args:
            data: 包含模板字段的字典，name/description/system_prompt/few_shots/
            variables/version/type 为必填。

        Returns:
            持久化后的 PromptTemplate 实例。
        """
        data = dict(data)
        if not data.get("code"):
            data["code"] = generate_biz_code("PRM")
        required = {"name", "description", "system_prompt", "few_shots", "variables",
                     "version", "type"}
        filtered = {k: v for k, v in data.items() if k in required or hasattr(PromptTemplate, k)}
        pt = PromptTemplate(**filtered)
        self.db.add(pt)
        await self.db.flush()
        return pt

    async def update(self, name: str, data: dict[str, Any]) -> PromptTemplate | None:
        """更新提示词模板（仅更新可编辑字段的非 None 值）。

        Args:
            name: 模板名称。
            data: 待更新的字段字典。

        Returns:
            更新后的 PromptTemplate 实例，不存在返回 None。
        """
        pt = await self.get_by_name(name)
        if not pt:
            return None
        updatable = {
            "description", "type", "system_prompt", "few_shots",
            "variables", "version", "is_active",
        }
        for k, v in data.items():
            if k in updatable and v is not None:
                setattr(pt, k, v)
        if "name" in data and data["name"]:
            pt.name = data["name"]
        await self.db.flush()
        return pt

    async def delete(self, name: str) -> bool:
        """硬删除提示词模板。

        Args:
            name: 模板名称。

        Returns:
            True 表示删除成功，False 表示不存在。
        """
        pt = await self.get_by_name(name)
        if not pt:
            return False
        await self.db.delete(pt)
        await self.db.flush()
        return True
