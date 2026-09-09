"""审计日志中间件 —— 自动记录 API 请求审计信息。"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.audit_log import AuditLog


async def log_audit(
    db: AsyncSession,
    user_id: uuid.UUID | None = None,
    action: str = "api_call",
    resource: str = "unknown",
    resource_id: str | None = None,
    detail: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    status: str = "success",
) -> None:
    """记录一条审计日志。不阻塞主业务流程。"""
    record = AuditLog(
        user_id=user_id, action=action, resource=resource,
        resource_id=resource_id, detail=detail or "",
        ip_address=ip_address, user_agent=user_agent, status=status,
    )
    db.add(record)
    await db.flush()
