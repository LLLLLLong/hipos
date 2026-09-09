"""权限快照缓存 —— 权限页「缓存状态 / 手动刷新」信息端点的数据源。

语义演进（权限收敛）：本模块曾承载 RBAC 裁决（role→permission 缓存 +
enforce，曾以 "Casbin" 自名，但从未引入 casbin 库、无 casbin_rule 表）。收敛后
裁决统一走 api.deps 的 capability —— JWT 角色码实时读 DB、凭证按声明 ∩ owner，
本模块**不再参与任何裁决**。保留的唯一职责：RBAC 变更后刷新角色名快照，供
GET /permissions/cache（状态）与 POST /permissions/refresh（前端权限页编辑角色
后调用，见 permissions 页 refreshCache）返回 roles_loaded / stale_ms 回馈计数。

使用方式：
    from src.core.permission_cache import _cache, refresh_permissions

    await refresh_permissions(db)      # 角色变更后调用，保持快照计数即时
"""

import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.rbac import Role


class PermissionSnapshot:
    """角色名快照 + 上次刷新时间 —— 信息端点返回 roles_loaded/stale_ms 用。"""

    def __init__(self) -> None:
        self._role_names: set[str] = set()
        self._refreshed_at = 0.0

    @property
    def role_names(self) -> set[str]:
        """当前快照中的全部角色名（展示用，非裁决）。"""
        return self._role_names

    @property
    def stale_ms(self) -> float:
        """距上次刷新的毫秒数。"""
        return (time.time() - self._refreshed_at) * 1000

    async def refresh(self, db: AsyncSession) -> None:
        """从数据库重载角色名集合，原子替换快照。"""
        rows = (await db.execute(select(Role))).scalars().all()
        self._role_names = {str(r.name) for r in rows}
        self._refreshed_at = time.time()


# 全局单例（状态端点消费；与裁决无关）
_cache = PermissionSnapshot()


async def refresh_permissions(db: AsyncSession) -> None:
    """刷新角色快照 —— RBAC 变更后调用，保持状态端点计数即时。"""
    await _cache.refresh(db)
