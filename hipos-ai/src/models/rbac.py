"""RBAC 数据模型 —— 角色、权限及关联表（只定义授权数据，不裁决）。

    User → UserRole → Role → RolePermission → Permission
    权限格式：resource:action（如 conversation:read、user:manage）

运行时裁决不在此层：统一走 src.api.deps 的 capability（JWT 角色码实时读 DB /
凭证按声明 ∩ owner），admin 按角色名短路为 *:*。曾自名 "Casbin" 的缓存裁决
已收敛删除（从未引入 casbin 库），仅剩角色快照见 src.core.permission_cache。
"""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.infra.database import Base


class Role(Base):
    """RBAC 角色定义。"""

    __tablename__ = "roles"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    permissions = relationship(
        "Permission", secondary="role_permissions", back_populates="roles"
    )
    users = relationship(
        "User", secondary="user_roles", back_populates="roles"
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Role {self.name!r}>"


class Permission(Base):
    """RBAC 权限定义 —— 格式 resource:action。"""

    __tablename__ = "permissions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    serial: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(String(255))
    # menu:{code} 可见性权限 → 对应菜单的外键（menu:write 等动作权限为 NULL）
    menu_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("menus.id"),
                     nullable=True, index=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())

    roles = relationship(
        "Role", secondary="role_permissions", back_populates="permissions"
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Permission {self.code!r}>"


class UserRole(Base):
    """用户-角色关联表。"""

    __tablename__ = "user_roles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    )


class RolePermission(Base):
    """角色-权限关联表。"""

    __tablename__ = "role_permissions"

    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("roles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    permission_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    )
