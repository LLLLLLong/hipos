"""WorkflowRepository —— 流程数据访问层。"""
import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.redact import redact_flow_definition
from src.models.workflow import Workflow


class WorkflowRepository:
    """工作流定义数据访问层。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def list_all(
        self,
        keyword: str = "",
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Workflow], int]:
        """分页返回流程列表与总数（按更新时间倒序）；keyword 非空时按名称/编号/描述任一模糊匹配。

        说明：ilike 对 NULL 描述列自然不命中，无需单独处理。
        """
        stmt = select(Workflow).order_by(Workflow.updated_at.desc())
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(or_(
                Workflow.name.ilike(like),
                Workflow.code.ilike(like),
                Workflow.description.ilike(like),
            ))
        total = (await self.db.execute(
            select(func.count()).select_from(stmt.subquery())
        )).scalar() or 0
        items = list((await self.db.execute(
            stmt.offset((page - 1) * page_size).limit(page_size)
        )).scalars().all())
        return items, total

    async def get_by_id(self, wf_id: uuid.UUID) -> Workflow | None:
        """按 ID 查流程，不存在返回 None。"""
        return await self.db.get(Workflow, wf_id)

    async def get_active_by_name(self, name: str) -> Workflow | None:
        """按名称查已发布的流程（status=active 且未禁用）。"""
        result = await self.db.execute(
            select(Workflow).where(
                Workflow.name == name,
                Workflow.status == "active",
                Workflow.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()

    async def list_active(self) -> list[Workflow]:
        """列出所有已发布且启用的流程（定时/Webhook 触发扫描范围）。"""
        stmt = select(Workflow).where(
            Workflow.status == "active",
            Workflow.is_active.is_(True),
        )
        return list((await self.db.execute(stmt)).scalars().all())

    async def create(self, data: dict[str, Any]) -> Workflow:
        """创建流程并 flush。"""
        wf = Workflow(**data)
        self.db.add(wf)
        await self.db.flush()
        return wf

    async def update(self, wf_id: uuid.UUID, data: dict[str, Any]) -> Workflow | None:
        """按 ID 更新流程已存在且非空的字段并 flush，不存在返回 None。"""
        wf = await self.get_by_id(wf_id)
        if not wf:
            return None
        for k, v in data.items():
            if hasattr(wf, k) and v is not None:
                setattr(wf, k, v)
        await self.db.flush()
        return wf

    async def delete(self, wf_id: uuid.UUID) -> bool:
        """物理删除流程记录。

        Args:
            wf_id: 流程 UUID。

        Returns:
            True 表示删除成功，False 表示记录不存在。
        """
        wf = await self.get_by_id(wf_id)
        if not wf:
            return False
        await self.db.delete(wf)
        await self.db.flush()
        return True

    @staticmethod
    def to_dict(wf: Workflow, redact: bool = True) -> dict[str, Any]:
        """序列化 API 响应；redact=True 时剥离 flow_definition 中的敏感内容。

        详情端点（编辑器加载画布）需传 redact=False 保留完整定义。
        """
        flow_definition = wf.flow_definition
        if redact:
            flow_definition = redact_flow_definition(flow_definition)
        return {
            "id": str(wf.id), "code": wf.code or "", "name": wf.name,
            "description": wf.description or "",
            "flow_definition": flow_definition,
            "status": wf.status or "draft",
            "is_active": bool(wf.is_active),
            "created_at": wf.created_at.isoformat() if wf.created_at else "",
            "updated_at": wf.updated_at.isoformat() if wf.updated_at else "",
        }
