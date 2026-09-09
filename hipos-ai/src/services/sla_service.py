"""SLA 超时升级服务 —— 定时扫描未在时限内解决的工单，逐级提档并写审计日志。"""

import asyncio
import logging
from datetime import datetime

from sqlalchemy import select

from src.core.audit import log_audit
from src.infra.database import AsyncSessionLocal
from src.models.ticket import Ticket

logger = logging.getLogger(__name__)

# 扫描间隔：5 分钟一次；优先级提档顺序（逐级提一档，最高档保持）
_SLA_POLL_SECONDS = 300
_PRIORITY_ORDER = ["low", "medium", "high", "urgent"]


def _escalate_priority(priority: str | None) -> str | None:
    """优先级逐级提一档：low → medium → high → urgent；urgent/未知/None 保持原级。"""
    if priority not in _PRIORITY_ORDER:
        return priority  # 未知/None 优先级不猜测，保持原级
    index = _PRIORITY_ORDER.index(priority)
    return _PRIORITY_ORDER[min(index + 1, len(_PRIORITY_ORDER) - 1)]


async def _escalate_overdue_tickets() -> None:
    """扫一遍超时未解决工单，逐级提档并写审计日志；任一步失败只记日志不抛出。"""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Ticket).where(
                Ticket.sla_deadline.is_not(None),
                Ticket.sla_deadline < datetime.now(),
                Ticket.status.not_in(("resolved", "closed")),
            )
        )
        for ticket in result.scalars().all():
            new_priority = _escalate_priority(ticket.priority)
            if new_priority == ticket.priority:
                continue  # 已到最高级或未知优先级：无需变更，跳过
            old_priority = ticket.priority
            ticket.priority = new_priority
            await log_audit(
                db,
                action="sla_escalate",
                resource="ticket",
                resource_id=ticket.ticket_no,
                detail=f"工单 {ticket.ticket_no} SLA 超时升级：{old_priority} → {new_priority}",
            )
            logger.info("SLA 超时升级 %s: %s → %s", ticket.ticket_no, old_priority, new_priority)
        await db.commit()


async def sla_check_loop() -> None:
    """后台扫描循环：每 5 分钟检查一次 SLA 超时工单并升级。

    DB 未就绪时只记一条简短 warning（不刷完整堆栈），恢复后自动继续。
    """
    db_down = False
    while True:
        try:
            await _escalate_overdue_tickets()
            db_down = False
        except Exception as exc:
            if not db_down:
                logger.warning(
                    "SLA 超时扫描失败（可能数据库未就绪），%s 秒后重试: %s",
                    _SLA_POLL_SECONDS, exc,
                )
                db_down = True
        await asyncio.sleep(_SLA_POLL_SECONDS)
