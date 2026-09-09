"""UserRepository —— 用户数据访问层（分页查询、批量导入、角色关联）。"""

import uuid
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.rbac import Role, UserRole
from src.models.user import User


class UserRepository:
    """用户数据访问仓库。"""

    def __init__(self, db: AsyncSession):
        """初始化用户仓库。"""
        self.db = db

    # ── 查询 ───────────────────────────────────────────

    async def get_by_id(self, user_id: uuid.UUID) -> User | None:
        """按 ID 查询用户，不存在返回 None。"""
        return await self.db.get(User, user_id)

    async def get_with_roles(self, user_id: uuid.UUID) -> User:
        """按 ID 查询用户（含预加载角色关联）。"""
        result = await self.db.execute(
            select(User).options(selectinload(User.roles)).where(User.id == user_id)
        )
        return result.scalar_one()

    async def get_by_username(self, username: str) -> User | None:
        """按用户名查询用户。"""
        result = await self.db.execute(select(User).where(User.username == username))
        return result.scalar_one_or_none()

    async def get_by_email(
        self, email: str, exclude_id: uuid.UUID | None = None
    ) -> User | None:
        """按邮箱查询用户；exclude_id 用于编辑时排除自身。"""
        stmt = select(User).where(User.email == email)
        if exclude_id is not None:
            stmt = stmt.where(User.id != exclude_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_with_roles(
        self, search: str | None, skip: int, limit: int
    ) -> tuple[list[User], int]:
        """分页查询用户列表（按创建时间倒序），返回 (用户列表, 总数)。

        支持按用户名/邮箱/姓名模糊搜索。
        """
        stmt = select(User).options(selectinload(User.roles))
        if search:
            pattern = f"%{search}%"
            stmt = stmt.where(
                (User.username.ilike(pattern))
                | (User.email.ilike(pattern))
                | (User.full_name.ilike(pattern))
            )
        total = (
            await self.db.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar() or 0
        rows = (
            await self.db.execute(
                stmt.order_by(User.created_at.desc()).offset(skip).limit(limit)
            )
        ).unique().scalars().all()
        return list(rows), total

    async def stats(self, since: datetime) -> dict[str, int]:
        """统计用户总数 / 活跃数 / since 之后新增数。"""
        total = (await self.db.execute(select(func.count(User.id)))).scalar() or 0
        active = (
            await self.db.execute(
                select(func.count(User.id)).where(User.is_active.is_(True))
            )
        ).scalar() or 0
        today_new = (
            await self.db.execute(
                select(func.count(User.id)).where(User.created_at >= since)
            )
        ).scalar() or 0
        return {"total": total, "active": active, "today_new": today_new}

    # ── 写入 ───────────────────────────────────────────

    async def create(
        self, username: str, email: str, hashed_password: str, code: str,
        full_name: str | None = None,
    ) -> User:
        """创建用户（add + flush，不提交）。"""
        user = User(username=username, email=email, hashed_password=hashed_password,
                    full_name=full_name, code=code)
        self.db.add(user)
        await self.db.flush()
        return user

    async def delete(self, user: User) -> None:
        """硬删除用户并 flush。"""
        await self.db.delete(user)
        await self.db.flush()

    # ── 角色 ───────────────────────────────────────────

    async def role_by_name(self, name: str) -> Role | None:
        """按名称查询角色。"""
        result = await self.db.execute(select(Role).where(Role.name == name))
        return result.scalar_one_or_none()

    async def assign_role(self, user: User, role_name: str) -> None:
        """为用户关联角色 —— 角色存在时创建 UserRole 关联记录。"""
        role = await self.role_by_name(role_name)
        if role:
            self.db.add(UserRole(user_id=user.id, role_id=role.id))
            await self.db.flush()

    async def replace_roles(self, user: User, role_names: list[str]) -> None:
        """全量替换用户角色：清空旧关联后逐个关联。"""
        await self.db.execute(delete(UserRole).where(UserRole.user_id == user.id))
        for name in role_names:
            await self.assign_role(user, name)

    # ── 批量导入 ───────────────────────────────────────

    async def existing_usernames(self, usernames: list[str]) -> set[str]:
        """批量查询已存在的用户名集合（一次性 IN 查询，避免逐条 select）。"""
        if not usernames:
            return set()
        rows = (
            await self.db.execute(
                select(User.username).where(User.username.in_(usernames))
            )
        ).all()
        return {row[0] for row in rows}
