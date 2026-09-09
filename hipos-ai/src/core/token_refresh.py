"""JWT Refresh Token 机制 —— access token 短时效 + refresh token 长时效。

refresh token 持久化到 DB（仅存哈希），重启/多 worker 均可用：
- 一次性消费：refresh 后旧 token 置 revoked_at，签发新 token 对（轮换）
- 消费时校验用户存在且 is_active

/refresh → 用 refresh_token 换取新的 access_token
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.core.security import create_token
from src.models.rbac import Role
from src.models.refresh_token import RefreshToken
from src.models.user import User

REFRESH_TTL_DAYS = 7


def _hash_token(token: str) -> str:
    """计算 refresh token 的 SHA-256 哈希（DB 中只存哈希，防拖库）。"""
    return hashlib.sha256(token.encode()).hexdigest()


async def create_refresh_token(db: AsyncSession, user_id: str) -> str:
    """生成 refresh token，返回明文给客户端，服务端仅存哈希。"""
    token = secrets.token_urlsafe(32)
    db.add(RefreshToken(
        token_hash=_hash_token(token),
        user_id=uuid.UUID(user_id),
        expires_at=datetime.utcnow() + timedelta(days=REFRESH_TTL_DAYS),
    ))
    await db.flush()
    return token


async def consume_refresh_token(
    db: AsyncSession, refresh_token: str
) -> tuple[str, str, User] | None:
    """一次性消费 refresh token → 签发新 token 对（轮换）。

    校验：哈希存在、未吊销、未过期、对应用户存在且 is_active。
    任意一项不满足返回 None。
    """
    row = (await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == _hash_token(refresh_token))
    )).scalar_one_or_none()
    now = datetime.utcnow()
    if not row or row.revoked_at is not None or row.expires_at < now:
        return None

    user = (await db.execute(
        select(User).options(selectinload(User.roles).selectinload(Role.permissions))
        .where(User.id == row.user_id)
    )).scalar_one_or_none()
    if not user or not user.is_active:
        return None

    # 轮换：旧 token 置吊销，签发新 token 对
    row.revoked_at = now
    roles = [r.name for r in (user.roles or [])]
    new_access = create_token(str(user.id), roles)
    new_refresh = await create_refresh_token(db, str(user.id))
    await db.flush()
    return new_access, new_refresh, user


async def revoke_user_tokens(db: AsyncSession, user_id: uuid.UUID) -> None:
    """吊销指定用户的全部 refresh token（改密/管理员重置密码时调用）。"""
    await db.execute(
        sql_update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.utcnow())
    )


async def revoke_one_token(db: AsyncSession, refresh_token: str) -> None:
    """吊销单个 refresh token（登出时调用）。"""
    await db.execute(
        sql_update(RefreshToken)
        .where(
            RefreshToken.token_hash == _hash_token(refresh_token),
            RefreshToken.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.utcnow())
    )
