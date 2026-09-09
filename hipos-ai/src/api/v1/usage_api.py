"""嵌入方用量 API —— 按调用凭证主体归集的用量视图。

GET /api/v1/usage/principals?days=30&user_id=可选
  → owner 自看（默认）：当前用户名下 API Key / Agent SA 的调用/成本/token 聚合，
    含凭证 name/key_prefix 供嵌入方用量页渲染；
  → admin 跨用户（传 user_id 且非本人）：查看任意用户名下凭证用量（管理员审计面）。
读面开放不挂 scope（同 /dashboard/stats 站内统计语义；嵌入方写面已由 scope 收口）。
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.core.token_tracker import get_principal_usage_stats
from src.infra.database import get_db
from src.models.api_key import ApiKey
from src.models.service_account import AgentServiceAccount
from src.models.user import User

router = APIRouter(prefix="/usage", tags=["usage"])


@router.get("/principals")
async def usage_by_principal(
    days: int = Query(30, ge=1, le=365),
    user_id: uuid.UUID | None = Query(None, description="admin 跨用户查看指定用户名下凭证用量"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """当前用户名下调用凭证的用量聚合；admin 传 user_id 可跨用户查看。

    Returns:
        {"items": [{principal_kind, principal_id, name, key_prefix, calls,
                    error_calls, tokens, cost, last_used_at}], "total": {...}}。
    """
    # admin 门禁：user_id 参数动态判定，无法用静态依赖注入
    if user_id is not None and user_id != user.id:
        if "admin" not in {r.name for r in user.roles}:
            raise HTTPException(status_code=403, detail="权限不足：仅管理员可查看他人用量")
        uid = user_id
    else:
        uid = user.id

    # 凭证展示字段一次取：API Key（by user_id）+ Agent SA（by owner_id）
    keys = (await db.execute(
        select(ApiKey.id, ApiKey.name, ApiKey.key_prefix).where(ApiKey.user_id == uid)
    )).all()
    sas = (await db.execute(
        select(AgentServiceAccount.id, AgentServiceAccount.name, AgentServiceAccount.key_prefix)
        .where(AgentServiceAccount.owner_id == uid)
    )).all()
    meta = {("api_key", k.id): {"name": k.name, "key_prefix": k.key_prefix} for k in keys}
    meta.update(
        {("agent_sa", s.id): {"name": s.name, "key_prefix": s.key_prefix} for s in sas}
    )

    stats = await get_principal_usage_stats(db, [pid for _, pid in meta], days)
    items = []
    for it in stats["items"]:
        display = meta.get((it["principal_kind"], uuid.UUID(it["principal_id"])))
        if display is None:
            continue  # 凭证已删（principal_id 无 FK 用量行保留）→ 无展示字段，跳过
        items.append({
            "principal_kind": it["principal_kind"],
            "principal_id": it["principal_id"],
            **display,
            "calls": it["calls"],
            "error_calls": it["error_calls"],
            "tokens": it["tokens"],
            "cost": it["cost"],
            "last_used_at": it["last_used_at"],
        })
    total = {
        "calls": sum(i["calls"] for i in items),
        "error_calls": sum(i["error_calls"] for i in items),
        "tokens": sum(i["tokens"] for i in items),
        "cost": round(sum(i["cost"] for i in items), 4),
    }
    return {"items": items, "total": total, "days": days}
