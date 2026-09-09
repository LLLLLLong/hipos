"""登录/注册/刷新限流 —— 无 Redis，用 login_attempts 表实现。

- 登录：key=login_user:{username} 与 login_ip:{ip}，连续失败 5 次锁定 15 分钟
- 注册：key=register_ip:{ip}，每小时最多 10 次
- 刷新：key=refresh_ip:{ip}，失败 30 次/小时锁定
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.login_attempt import LoginAttempt

MAX_LOGIN_FAILURES = 5
LOCKOUT_MINUTES = 15
REGISTER_MAX_ATTEMPTS = 10
REGISTER_WINDOW_MINUTES = 60
REFRESH_MAX_FAILURES = 30
REFRESH_WINDOW_MINUTES = 60


async def is_locked(db: AsyncSession, key: str) -> bool:
    """key 当前是否处于锁定状态（locked_until 未过期）。"""
    row = (await db.execute(
        select(LoginAttempt).where(LoginAttempt.key == key)
    )).scalar_one_or_none()
    return bool(row and row.locked_until and row.locked_until > datetime.utcnow())


async def record_failure(db: AsyncSession, key: str, max_failures: int, lock_minutes: int) -> bool:
    """累计一次失败/尝试；达到阈值则锁定并返回 True（下次请求即被 429）。

    注意：此处立即 commit —— 调用方（login/register/refresh）随后会 raise HTTPException，
    get_db 的 except 分支会 rollback；若不单独提交，限流记录会被回滚、永不落库。
    """
    row = (await db.execute(
        select(LoginAttempt).where(LoginAttempt.key == key)
    )).scalar_one_or_none()
    if not row:
        row = LoginAttempt(key=key, failed_count=0)
        db.add(row)
    row.failed_count = (row.failed_count or 0) + 1
    if row.failed_count >= max_failures:
        row.locked_until = datetime.utcnow() + timedelta(minutes=lock_minutes)
        row.failed_count = 0
        await db.commit()
        return True
    await db.commit()
    return False


async def clear_attempts(db: AsyncSession, key: str) -> None:
    """登录成功后清除对应限流记录。"""
    row = (await db.execute(
        select(LoginAttempt).where(LoginAttempt.key == key)
    )).scalar_one_or_none()
    if row:
        await db.delete(row)
        await db.flush()
