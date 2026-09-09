"""ConnectorRepository / ConnectorCallRepository —— 连接器与调用记录数据访问层。"""

import uuid
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.codegen import generate_biz_code
from src.models.connector import Connector, ConnectorCall


class ConnectorRepository:
    """连接器配置数据访问层。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def list_all(
        self, page: int = 1, page_size: int = 20, keyword: str | None = None
    ) -> tuple[list[Connector], int]:
        """分页返回连接器列表与总数（按创建时间倒序）。

        keyword 可选：ilike 模糊匹配编号 code / 名称 name / 描述 description（综合搜索）。
        """
        conditions = []
        if keyword:
            like = f"%{keyword}%"
            conditions.append(
                or_(
                    Connector.code.ilike(like),
                    Connector.name.ilike(like),
                    Connector.description.ilike(like),
                )
            )
        total = (
            await self.db.execute(select(func.count()).select_from(Connector).where(*conditions))
        ).scalar() or 0
        items = list(
            (
                await self.db.execute(
                    select(Connector)
                    .where(*conditions)
                    .order_by(Connector.created_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return items, total

    async def get_by_id(self, connector_id: uuid.UUID) -> Connector | None:
        """按 ID 查连接器，不存在返回 None。"""
        r = await self.db.execute(select(Connector).where(Connector.id == connector_id))
        return r.scalar_one_or_none()

    async def get_by_name(self, name: str) -> Connector | None:
        """按名称查连接器，不存在返回 None。"""
        r = await self.db.execute(select(Connector).where(Connector.name == name))
        return r.scalar_one_or_none()

    async def create(self, data: dict[str, Any]) -> Connector:
        """创建连接器并 flush；未显式指定 code 时自动生成 CONN-YYYYMMDD-xxxx。"""
        # 未显式指定编号时自动生成唯一业务编号（DB 唯一约束兜底）
        # 格式：CONN-YYYYMMDD-xxxx（日期为创建日，xxxx 为 4 位随机 hex）
        data = dict(data)
        if not data.get("code"):
            data["code"] = generate_biz_code("CONN")
        connector = Connector(**data)
        self.db.add(connector)
        await self.db.flush()
        return connector

    async def update(self, connector_id: uuid.UUID, data: dict[str, Any]) -> Connector | None:
        """按 ID 更新连接器非空字段并 flush，不存在返回 None。"""
        connector = await self.get_by_id(connector_id)
        if not connector:
            return None
        for key, value in data.items():
            if value is not None:
                setattr(connector, key, value)
        await self.db.flush()
        return connector

    async def delete(self, connector_id: uuid.UUID) -> bool:
        """按 ID 物理删除连接器，成功返回 True，不存在返回 False。"""
        connector = await self.get_by_id(connector_id)
        if not connector:
            return False
        await self.db.delete(connector)
        await self.db.flush()
        return True

    @staticmethod
    def to_dict(connector: Connector) -> dict[str, Any]:
        """序列化 API 响应；凭据 auth_config 不回显，置 {hidden: True}。"""
        return {
            "id": str(connector.id),
            "code": connector.code or "",
            "name": connector.name,
            "description": connector.description or "",
            "type": connector.type or "webhook",
            "base_url": connector.base_url or "",
            "auth_type": connector.auth_type or "none",
            # 凭据不回显（读取时隐藏；写操作执行仍用 DB 原值，仅创建时确认一次）
            "auth_config": {"hidden": True},
            "field_map": connector.field_map if connector.field_map is not None else {},
            "is_active": bool(connector.is_active),
            "created_at": (connector.created_at.isoformat() if connector.created_at else ""),
            "updated_at": (connector.updated_at.isoformat() if connector.updated_at else ""),
        }


class ConnectorCallRepository:
    """连接器调用记录数据访问层。"""

    def __init__(self, db: AsyncSession):
        """注入数据库会话。"""
        self.db = db

    async def create(self, data: dict[str, Any]) -> ConnectorCall:
        """创建调用记录并 flush。"""
        call = ConnectorCall(**data)
        self.db.add(call)
        await self.db.flush()
        return call

    async def get_by_id(self, call_id: uuid.UUID) -> ConnectorCall | None:
        """按 ID 查调用记录，不存在返回 None。"""
        r = await self.db.execute(select(ConnectorCall).where(ConnectorCall.id == call_id))
        return r.scalar_one_or_none()

    async def list_by_connector(
        self, connector_id: uuid.UUID, page: int = 1, page_size: int = 20
    ) -> tuple[list[ConnectorCall], int]:
        """分页返回某连接器的调用记录列表与总数（按创建时间倒序）。"""
        where = ConnectorCall.connector_id == connector_id
        total = (
            await self.db.execute(select(func.count()).select_from(ConnectorCall).where(where))
        ).scalar() or 0
        items = list(
            (
                await self.db.execute(
                    select(ConnectorCall)
                    .where(where)
                    .order_by(ConnectorCall.created_at.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            )
            .scalars()
            .all()
        )
        return items, total

    async def find_success_by_key(
        self, connector_id: uuid.UUID, action_code: str, idempotency_key: str
    ) -> ConnectorCall | None:
        """按 (连接器, 动作 code, 幂等键) 查既有成功记录（最新一条）。

        幂等去重守卫用——命中则重放不再真实外呼；只查 success，失败记录不拦重试。
        """
        r = await self.db.execute(
            select(ConnectorCall)
            .where(
                ConnectorCall.connector_id == connector_id,
                ConnectorCall.action_code == action_code,
                ConnectorCall.idempotency_key == idempotency_key,
                ConnectorCall.status == "success",
            )
            .order_by(ConnectorCall.created_at.desc())
        )
        return r.scalars().first()

    async def list_failed(
        self,
        connector_id: uuid.UUID | None = None,
        action_code: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[tuple[ConnectorCall, str]], int]:
        """跨连接器失败调用明细（分页，按创建时间倒序），join 连接器取名称。

        只含可重试的失败（action_code 非空——无动作契约无法重建重试）；可按连接器/
        动作 code 过滤，供失败对账 drill-down。
        """
        conditions = [
            ConnectorCall.status == "failed",
            ConnectorCall.action_code.isnot(None),
        ]
        if connector_id is not None:
            conditions.append(ConnectorCall.connector_id == connector_id)
        if action_code is not None:
            conditions.append(ConnectorCall.action_code == action_code)
        total = (
            await self.db.execute(
                select(func.count()).select_from(ConnectorCall).where(*conditions)
            )
        ).scalar() or 0
        rows = (
            await self.db.execute(
                select(ConnectorCall, Connector.name)
                .join(Connector, Connector.id == ConnectorCall.connector_id)
                .where(*conditions)
                .order_by(ConnectorCall.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return [(call, name) for call, name in rows], total

    async def failure_ledger(self) -> list[dict[str, Any]]:
        """失败台账分组计数——按 (连接器, 动作 code) 聚合 failed 调用（计数倒序）。

        聚合仅覆盖可重试失败（action_code 非空）；返回计数 + 最近一次失败时间，
        具体错误与明细由 failed 列表钻取（避免组内取错误样本的窗口函数复杂度）。
        """
        count_col = func.count().label("failed_count")
        stmt = (
            select(
                Connector.id.label("connector_id"),
                Connector.name.label("connector_name"),
                ConnectorCall.action_code.label("action_code"),
                count_col,
                func.max(ConnectorCall.created_at).label("last_failed_at"),
            )
            .join(Connector, Connector.id == ConnectorCall.connector_id)
            .where(ConnectorCall.status == "failed", ConnectorCall.action_code.isnot(None))
            .group_by(Connector.id, Connector.name, ConnectorCall.action_code)
            .order_by(count_col.desc())
        )
        rows = (await self.db.execute(stmt)).all()
        return [
            {
                "connector_id": str(row.connector_id),
                "connector_name": row.connector_name,
                "action_code": row.action_code,
                "failed_count": row.failed_count,
                "last_failed_at": row.last_failed_at.isoformat() if row.last_failed_at else "",
            }
            for row in rows
        ]

    async def list_denied(
        self,
        connector_id: uuid.UUID | None = None,
        action_code: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[tuple[ConnectorCall, str]], int]:
        """跨连接器被拒调用明细（分页，按创建时间倒序），join 连接器取名称。

        被拒记录 = 写/破坏性动作未获流程授权未外呼；固定 error、带流程归因，
        补授权后由 /denied-replay 重放（不走失败重试）。
        """
        conditions = [
            ConnectorCall.status == "denied",
            ConnectorCall.action_code.isnot(None),
        ]
        if connector_id is not None:
            conditions.append(ConnectorCall.connector_id == connector_id)
        if action_code is not None:
            conditions.append(ConnectorCall.action_code == action_code)
        total = (
            await self.db.execute(
                select(func.count()).select_from(ConnectorCall).where(*conditions)
            )
        ).scalar() or 0
        rows = (
            await self.db.execute(
                select(ConnectorCall, Connector.name)
                .join(Connector, Connector.id == ConnectorCall.connector_id)
                .where(*conditions)
                .order_by(ConnectorCall.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return [(call, name) for call, name in rows], total

    async def denial_ledger(self) -> list[dict[str, Any]]:
        """被拒台账分组计数——按 (连接器, 动作 code) 聚合 denied 调用（计数倒序）。

        与失败台账同构；被拒记录固定 error 文案，不展开组内样本，明细由 denied 列表钻取。
        """
        count_col = func.count().label("denied_count")
        stmt = (
            select(
                Connector.id.label("connector_id"),
                Connector.name.label("connector_name"),
                ConnectorCall.action_code.label("action_code"),
                count_col,
                func.max(ConnectorCall.created_at).label("last_denied_at"),
            )
            .join(Connector, Connector.id == ConnectorCall.connector_id)
            .where(ConnectorCall.status == "denied", ConnectorCall.action_code.isnot(None))
            .group_by(Connector.id, Connector.name, ConnectorCall.action_code)
            .order_by(count_col.desc())
        )
        rows = (await self.db.execute(stmt)).all()
        return [
            {
                "connector_id": str(row.connector_id),
                "connector_name": row.connector_name,
                "action_code": row.action_code,
                "denied_count": row.denied_count,
                "last_denied_at": row.last_denied_at.isoformat() if row.last_denied_at else "",
            }
            for row in rows
        ]

    async def list_anomalies(
        self, page: int = 1, page_size: int = 20
    ) -> tuple[list[tuple[ConnectorCall, str]], int]:
        """调用异常台账：失败+被拒合并明细（分页，按创建时间倒序），join 连接器取名称。

        覆盖 status ∈ {failed, denied} 且 action_code 非空（无动作契约无法重建/放行）。
        行内以 status 区分处置：failed 可批量重试（/calls/batch-retry）；denied 为写/
        破坏性动作未获授权未外呼，可补授权后由 /denied-replay 重放，不走失败重试。
        """
        conditions = [
            ConnectorCall.status.in_(["failed", "denied"]),
            ConnectorCall.action_code.isnot(None),
        ]
        total = (
            await self.db.execute(
                select(func.count()).select_from(ConnectorCall).where(*conditions)
            )
        ).scalar() or 0
        rows = (
            await self.db.execute(
                select(ConnectorCall, Connector.name)
                .join(Connector, Connector.id == ConnectorCall.connector_id)
                .where(*conditions)
                .order_by(ConnectorCall.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        return [(call, name) for call, name in rows], total

    @staticmethod
    def to_dict(call: ConnectorCall) -> dict[str, Any]:
        """序列化调用记录为 API 响应 dict。"""
        return {
            "id": str(call.id),
            "connector_id": str(call.connector_id),
            "workflow_id": str(call.workflow_id) if call.workflow_id else None,
            "execution_id": str(call.execution_id) if call.execution_id else None,
            "status": call.status or "",
            "request_payload": call.request_payload if call.request_payload is not None else {},
            "response_payload": call.response_payload,
            "http_status": call.http_status,
            "error": call.error,
            "duration_ms": call.duration_ms or 0,
            # 幂等键随记录回显（可空；失败重试会复用它，历史可据此排查同 key 相关记录）
            "idempotency_key": call.idempotency_key,
            "created_at": call.created_at.isoformat() if call.created_at else "",
        }
