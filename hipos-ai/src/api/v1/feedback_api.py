"""反馈 API。

POST   /api/v1/feedback         → 提交反馈
GET    /api/v1/feedback         → 反馈列表
GET    /api/v1/feedback/stats   → 反馈统计
"""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user
from src.core.pagination import paginate
from src.infra.database import get_db
from src.models.feedback import Feedback
from src.models.user import User
from src.schemas.feedback import FeedbackCreate

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("", status_code=201)
async def submit_feedback(data: FeedbackCreate, db: AsyncSession = Depends(get_db),
                           user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/feedback → 提交反馈（点赞/点踩）。

    Args:
        data: 反馈请求体（message_id/conversation_id/rating/comment/category）。
        db: 数据库异步会话。
        user: 当前登录用户（需要认证）。

    Returns:
        dict: {"id", "rating", "message": "感谢反馈"}，状态码 201。
    """
    feedback = Feedback(
        user_id=user.id,
        message_id=data.message_id,
        conversation_id=data.conversation_id,
        rating=data.rating, comment=data.comment, category=data.category or None,
    )
    db.add(feedback)
    await db.flush()
    return {"id": str(feedback.id), "rating": data.rating, "message": "感谢反馈"}


@router.get("")
async def list_feedback(db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user),
                         page: int = Query(1, ge=1),
                         page_size: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
    """GET /api/v1/feedback → 反馈列表（按创建时间倒序分页，仅展示当前用户自己的反馈）。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户。
        page: 页码，默认 1。
        page_size: 每页条数，默认 20，最大 100。

    Returns:
        dict: {"items", "total", "page", "total_pages"}。
    """
    stmt = (select(Feedback).where(Feedback.user_id == user.id)
            .order_by(Feedback.created_at.desc()))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar() or 0
    rows = (await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    items = [{"id": str(r.id), "rating": r.rating, "comment": r.comment or "",
              "category": r.category or "", "resolved": r.resolved,
              "created_at": r.created_at.isoformat() if r.created_at else ""}
             for r in rows]
    return paginate(items, total, page, page_size)


@router.get("/stats")
async def feedback_stats(db: AsyncSession = Depends(get_db),
                         user: User = Depends(get_current_user)) -> dict[str, Any]:
    """GET /api/v1/feedback/stats → 反馈统计（仅统计当前用户自己的反馈）。

    Args:
        db: 数据库异步会话。
        user: 当前登录用户。

    Returns:
        dict: {"total", "by_rating": {"like": n, "dislike": n}, "by_category": {...}, "message"}。
    """
    mine = Feedback.user_id == user.id
    total = (await db.execute(select(func.count(Feedback.id)).where(mine))).scalar() or 0
    likes = (await db.execute(
        select(func.count(Feedback.id)).where(mine, Feedback.rating == "like"))).scalar() or 0
    dislikes = (await db.execute(
        select(func.count(Feedback.id)).where(mine, Feedback.rating == "dislike"))).scalar() or 0
    cats: dict[str, int] = {
        c: n for c, n in (await db.execute(
            select(Feedback.category, func.count(Feedback.id))
            .where(mine, Feedback.category.isnot(None))
            .group_by(Feedback.category)
        )).all() if c is not None
    }
    return {"total": total, "by_rating": {"like": likes, "dislike": dislikes},
            "by_category": cats, "message": "V2.0"}
