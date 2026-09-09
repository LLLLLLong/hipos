"""测试共享 DB 小工具 —— 为 PG 强制外键补父行。

PostgreSQL 即时校验外键，直写 user_id 等外键列必须已落父行；这里提供在建好会话内
插父行并 flush 的最小帮助函数，调用方按需在插子行前 commit。
"""

import uuid

from src.models.user import User


async def add_user(db, *, name: str = "u") -> uuid.UUID:
    """在当前 db 会话新增一个最小可用用户并 flush，返回其 UUID（作 FK 父行）。"""
    uid = uuid.uuid4()
    db.add(User(
        id=uid, code=f"{name}-{uid.hex[:6]}", username=f"{name}-{uid.hex[:8]}",
        email=f"{name}-{uid.hex[:8]}@test.local", hashed_password="x",
    ))
    await db.flush()
    return uid
