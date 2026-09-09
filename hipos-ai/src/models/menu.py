"""菜单 ORM —— 侧边栏导航数据入库（替代前端硬编码 NAV，DB 驱动）。

code 同时是页面 activeKey 与 menu:{code} 权限锚点。
层级约定：parent_id="0"（哨兵，因非 UUID 故用字符串列）= 顶级；
parent_ids 为祖先链（含哨兵不含自身），如 "0" 或 "0,<父id>"。
"""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from src.infra.database import Base


class Menu(Base):
    """菜单项定义。"""

    __tablename__ = "menus"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    serial: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    path: Mapped[str] = mapped_column(String(128), nullable=False)
    icon: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    parent_id: Mapped[str] = mapped_column(String(36), nullable=False, default="0", index=True)
    # 祖先链（含 "0" 哨兵，不含自身），父变更时由 service 级联刷新
    parent_ids: Mapped[str] = mapped_column(String(255), nullable=False, default="0")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.now(), onupdate=datetime.now
    )

    def __repr__(self) -> str:
        """模型调试表示。"""
        return f"<Menu {self.code!r}>"
