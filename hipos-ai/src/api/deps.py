"""API 通用依赖项。

认证链：HttpOnly Cookie > JWT Bearer > API Key Bearer > Agent SA Bearer
工具级别权限 + API Key scopes 强制执行

权限收敛（决策层统一）：每次认证按主体种类推导单一 capability 能力码集
写入 request.state.capability；require_permission / require_scope 共用同一
匹配实现，仅 JWT 是否短路不同。能力码口径：
- JWT          = 角色权限码集（admin 角色短路为 ["*:*"]）
- api_key      = owner 实时角色码 ∩ 声明窗口（"*" 声明 = owner 实时代理；admin
                 owner 的具名声明集即能力集 → key ≤ owner 恒成立，防自授权提权）
- agent_sa     = 声明集（创建时已校验 ⊆ owner，运行时冻结，owner 角色变化不扩缩）
"""

import hashlib
import logging
import re
import uuid as _uuid
from collections.abc import Awaitable, Callable

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.core.security import decode_token
from src.core.usage_context import set_usage_principal
from src.infra.database import get_db
from src.models.user import User
from src.services.retrieval_boundary import RetrievalSubject

logger = logging.getLogger(__name__)
security = HTTPBearer(auto_error=False)

# scope 格式：resource:action；resource 需字母开头或为 *（通配整资源，即 *:*），
# action 段允许 *（resource:* 通配 action）。与 permissions_api 权限码同形。
_SCOPE_RE = re.compile(r"^(?:[a-zA-Z][a-zA-Z0-9_-]*|\*):[a-zA-Z0-9_*\-]{1,63}$")


def validate_scopes(scopes: str) -> None:
    """校验逗号分隔 scope 列表：非空、每项为 resource:action（action 可 *）/
    通配 * / 超级 *:*，否则抛 400。

    Args:
        scopes: 逗号分隔的权限范围字符串。

    Raises:
        HTTPException: 400 当列表为空或含格式不合法的项时。
    """
    items = [s.strip() for s in scopes.split(",") if s.strip()]
    if not items:
        raise HTTPException(status_code=400, detail="scopes 不能为空")
    for s in items:
        if s != "*" and not _SCOPE_RE.fullmatch(s):
            raise HTTPException(
                status_code=400, detail=f"scope 格式不合法: {s}（需 resource:action）"
            )


# ── capability 推导（统一裁决的唯一事实来源）──────────────────

def _role_codes(user: User) -> list[str]:
    """角色集 → 权限码能力集；admin 角色名短路为超级 ["*:*"]（唯一 admin 豁免判定）。"""
    codes: list[str] = []
    roles = getattr(user, "roles", None) or []
    for role in roles:
        name = getattr(role, "name", role)
        if isinstance(name, str) and name.lower() == "admin":
            return ["*:*"]
        for perm in role.permissions or []:
            code = getattr(perm, "code", None)
            if code and code not in codes:
                codes.append(code)
    return codes


def _scope_covers(scope: str, code: str) -> bool:
    """声明 scope 是否覆盖某能力码（用于具名 scope key 与 owner 角色码求交）。"""
    if scope in ("*", "*:*"):
        return True
    if scope == code:
        return True
    s_res, _, s_act = scope.partition(":")
    c_res, _, _ = code.partition(":")
    return s_act == "*" and s_res == c_res


def _credential_capability(owner_codes: list[str], scopes: list[str]) -> list[str]:
    """api_key 有效能力：scope 声明与 owner 实时角色能力求交（防自授权提权）。

    - "*" 声明 = owner 实时代理：跟随 owner 角色变化实时扩缩。
    - admin owner（*:*）：具名声明集即能力集（最小权限委托，冻结于声明）。
    - 其余 owner：仅保留被 owner 角色码覆盖的声明 → key ≤ owner 恒成立。
    """
    if "*" in scopes:
        return owner_codes if "*:*" not in owner_codes else ["*:*"]
    if "*:*" in owner_codes:
        return list(scopes)
    return [c for c in owner_codes if any(_scope_covers(s, c) for s in scopes)]


def _declared_capability(scopes: list[str]) -> list[str]:
    """SA / 声明集主体的能力：声明字面集；"*"（仅超级 owner 可授）展开为全量。"""
    if "*" in scopes:
        return ["*:*"] + [s for s in scopes if s != "*"]
    return list(scopes)


def _store_capability(request: Request, method: str, user: User, scopes: list[str] | None) -> None:
    """按主体种类推导能力码集并写入 request.state.capability。"""
    if method == "jwt":
        request.state.capability = _role_codes(user)
    elif method == "api_key":
        request.state.capability = _credential_capability(_role_codes(user), scopes or ["*"])
    else:  # agent_sa
        request.state.capability = _declared_capability(scopes or [])


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User:
    """当前用户认证依赖 —— 依次尝试 JWT / API Key / Agent SA 三种方式。

    认证链：HttpOnly Cookie > JWT Bearer > API Key Bearer > Agent SA Bearer。
    1. JWT：decode_token 校验签名/过期/吊销，按 sub 加载活跃用户并预载角色与权限；
    2. API Key：sha256 比对 key_hash，校验 is_active 且未过期，注入
       request.state.scopes（scope 强制）；capability = owner 实时角色码 ∩ 声明窗口；
    3. Agent SA：按 api_key_hash 匹配，capability = 自身 scopes 声明集（不继承 owner
       角色，owner 角色变化不扩缩 —— 权限收敛）；返回的 user 仅保留 owner 标识
       （id 归属/用量记账），roles 置空（management 面不随 owner 授权）。
    任一方式命中即返回对应用户并写入 request.state.auth_method / capability。

    Args:
        request: 请求对象（读取 access_token cookie、写入认证状态）。
        credentials: HTTPBearer 解析出的 Authorization 凭证。
        db: 数据库会话。

    Returns:
        User: 认证通过的用户对象（JWT/API Key 路径 roles/permissions 已预加载）。

    Raises:
        HTTPException: 401 当无 token 或三种认证方式均未命中时。
    """
    token: str | None = None
    if credentials:
        token = credentials.credentials
    elif "access_token" in request.cookies:
        token = request.cookies["access_token"]

    if not token:
        raise HTTPException(status_code=401, detail="请先登录")

    from src.models.rbac import Role

    # 1. JWT 认证
    try:
        payload = decode_token(token)
        user_id = payload.get("sub", "")
        if user_id:
            result = await db.execute(
                select(User).where(User.id == _uuid.UUID(user_id))
                .options(selectinload(User.roles).selectinload(Role.permissions))
            )
            user = result.scalar_one_or_none()
            if user and user.is_active:
                request.state.auth_method = "jwt"
                # 强制改密闸（交付）：默认口令建档用户首登须改密，改密前业务端点被
                # _capability_requirement._check 拦截；auth/me·change-password·logout
                # 不经该依赖天然放行（前端据此引导跳改密页）
                request.state.must_reset = bool(user.must_change_password)
                _store_capability(request, "jwt", user, None)
                return user
    except Exception:
        # JWT 认证失败（token 无效/过期等）→ 回落后续认证方式，属预期
        logger.debug("JWT 认证失败，尝试 API Key / Agent SA 认证", exc_info=True)

    # 2. API Key 认证 — scope 强制执行
    from src.models.api_key import ApiKey
    key_hash = hashlib.sha256(token.encode()).hexdigest()
    key_result = await db.execute(
        select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_active.is_(True))
    )
    key = key_result.scalar_one_or_none()
    if key and not key.is_expired():
        user_result = await db.execute(
            select(User).where(User.id == key.user_id)
            .options(selectinload(User.roles).selectinload(Role.permissions))
        )
        user = user_result.scalar_one_or_none()
        if user and user.is_active:
            request.state.auth_method = "api_key"
            key_scopes = [s.strip() for s in (key.scopes or "*").split(",")]
            request.state.scopes = key_scopes
            _store_capability(request, "api_key", user, key_scopes)
            # 检索边界：记录凭证主体 ID，供检索出口解析授权集合白名单
            request.state.principal_id = str(key.id)
            # 用量主体：本次调用归属该凭证（ContextVar 供记账出口落 principal 列）
            set_usage_principal("api_key", str(key.id))
            return user

    # 3. Agent SA — capability = 自身 scopes 声明集（不继承 owner 角色）
    from src.models.service_account import AgentServiceAccount
    sa_hash = hashlib.sha256(token.encode()).hexdigest()
    sa_result = await db.execute(
        select(AgentServiceAccount).where(
            AgentServiceAccount.api_key_hash == sa_hash, AgentServiceAccount.is_active.is_(True)
        )
    )
    sa = sa_result.scalar_one_or_none()
    if sa:
        # selectinload 使 roles 集合 loaded（persistent 未加载集合赋值会触发 async
        # lazy-load / DetachedInstanceError）；SA 不继承权限：owner 仅作归属/用量标识。
        user_result = await db.execute(
            select(User).where(User.id == sa.owner_id)
            .options(selectinload(User.roles).selectinload(Role.permissions))
        )
        user = user_result.scalar_one_or_none()
        if user and user.is_active:
            request.state.auth_method = "agent_sa"
            # 兜底默认（scopes 为空的存量行）与 schema/model 同串归拢——嵌入凭证 agent run
            # 收口联动含 agent:write，默认契约嵌入方可执行 agent 任务（见 schema 注释）
            sa_scopes = sa.scopes or "conversation:read,chat:write,agent:write"
            sa_list = [s.strip() for s in sa_scopes.split(",")]
            request.state.scopes = sa_list
            _store_capability(request, "agent_sa", user, sa_list)
            # 检索边界：记录凭证主体 ID，供检索出口解析授权集合白名单
            request.state.principal_id = str(sa.id)
            # 用量主体：本次调用归属该凭证（ContextVar 供记账出口落 principal 列）
            set_usage_principal("agent_sa", str(sa.id))
            # SA 是子 Agent 身份：management 面不随 owner 角色授权 —— roles 呈现为空。
            # user 与 role 均 expunge 脱离 session：collection 已 loaded 可安全替换
            # 空集（纯内存），role 反向 role.users 的修改不参与 flush —— 无关联删除
            # diff/autoflush 告警，请求末尾 commit 不触碰 owner 行/关联。
            db.expunge(user)
            for role in list(user.roles or []):
                db.expunge(role)
            user.roles = []
            return user

    raise HTTPException(status_code=401, detail="Token 无效或已过期")


async def get_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """管理员认证依赖 —— 当前用户须持有 admin 角色，否则 403。

    Args:
        current_user: get_current_user 认证得到的用户。

    Returns:
        User: 管理员用户对象。

    Raises:
        HTTPException: 403 当用户角色名中不含 admin 时。
    """
    if "admin" not in {r.name for r in current_user.roles}:
        raise HTTPException(status_code=403, detail="权限不足")
    return current_user


def _capability_match(caps: list[str], resource: str, action: str) -> bool:
    """统一匹配：能力码集中是否覆盖 resource:action（精确 / resource:* / 超级 * 与 *:*）。"""
    target = f"{resource}:{action}"
    resource_wild = f"{resource}:*"
    for c in caps:
        if c in ("*", "*:*") or c == target or c == resource_wild:
            return True
    return False


def _deny_403(detail: str) -> HTTPException:
    """统一 403 拒绝（异常细节只写固定消息，不泄露内部）。"""
    return HTTPException(status_code=403, detail=detail)


def _capability_requirement(
    resource: str,
    action: str,
    *,
    jwt_role_check: bool,
    internal_only: bool = False,
) -> Callable[..., Awaitable[User]]:
    """统一能力裁决依赖 —— 单一实现，require_permission / require_scope / 站内专用共享。

    jwt_role_check=True  (require_permission)：JWT 也按角色码能力裁决（admin 短路）；
    jwt_role_check=False (require_scope)：JWT 短路放行（共享核心能力，访问权由登录身份决定），
      非 JWT 仍按各自 capability 精确匹配。
    internal_only=True：仅站内 JWT 可过（documents CRUD 读面关给外部主体），外部一律 403。
    """

    async def _check(
        request: Request,
        user: User = Depends(get_current_user),
    ) -> User:
        method = getattr(request.state, "auth_method", "jwt")
        # 强制改密闸：默认口令用户改密前一律拒绝业务端点（仅 auth/me·change-password·
        # logout 可过——它们不依赖本校验）。与权限不足同返回 403，前端据
        # must_change_password 已预跳改密页。API Key / Agent SA 为机器凭证不受限。
        if getattr(request.state, "must_reset", False):
            raise _deny_403("请先修改初始密码后再使用系统")
        if internal_only and method != "jwt":
            raise _deny_403(
                "文档原文仅站内管理可读：对外文档数据唯一出口为知识库检索面（RAG/工具）"
            )
        if method == "jwt" and not jwt_role_check:
            return user
        caps = getattr(request.state, "capability", None)
        if caps is None:  # 直调单测等未走 get_current_user 的兜底推导
            caps = _role_codes(user) if method == "jwt" else (request.state.scopes or [])
        if _capability_match(caps, resource, action):
            return user
        raise _deny_403(f"权限不足：需要 {resource}:{action}")

    return _check


def require_permission(resource: str, action: str) -> Callable[..., Awaitable[User]]:
    """RBAC 权限依赖 —— 统一能力裁决（JWT 角色码 / 外部按 capability），无权限 403。

    旧语义（Casbin owner 角色 + scope 双轴）收敛为 request.state.capability 单一判定：
    JWT 走角色码（admin 短路），API Key / Agent SA 走各自 capability（≤ owner）。
    用法：
        @router.post("")
        async def create(..., user: User = Depends(require_permission("connector", "write"))):
    """
    return _capability_requirement(resource, action, jwt_role_check=True)


def require_scope(resource: str, action: str) -> Callable[..., Awaitable[User]]:
    """能力 scope 依赖 —— JWT 短路放行，非 JWT 按各自 capability 精确匹配。

    用于 chat 这类「所有登录用户可用的核心能力」端点：JWT 站内用户直接放行
    （访问权由登录身份决定）；API Key / Agent SA 须声明 {resource}:{action}（或
    resource:* / *）。与 require_permission 同一裁决实现，差别仅是 JWT 是否检查角色码。
    用法：
        user: User = Depends(require_scope("chat", "write"))
    """
    return _capability_requirement(resource, action, jwt_role_check=False)


def require_internal_permission(resource: str, action: str) -> Callable[..., Awaitable[User]]:
    """站内管理专用依赖 —— 仅 JWT 可过 + 角色码能力裁决（documents CRUD 读面）。

    文档数据对 SDK 的唯一合法出口 = 已过集合授权白名单（collection_access）的检索面
    （rag /search·/query + 工具/workflow knowledge）；documents CRUD 归站内管理，
    外部主体（API Key / Agent SA）即使 scope 含 document:read 也一律 403。
    """
    return _capability_requirement(resource, action, jwt_role_check=True, internal_only=True)


def subject_capability(request: Request, user: User) -> list[str]:
    """取当前请求主体的 capability 能力码集（认证时已推导，供 handler 内工具策略等消费）。

    兜底：state 未写入时按主体种类现场推导（直调场景）。
    """
    caps = getattr(request.state, "capability", None)
    if caps is not None:
        return list(caps)  # list() 消除 state Any 传播；认证时以 list[str] 写入
    method = getattr(request.state, "auth_method", "jwt")
    scopes = getattr(request.state, "scopes", None)
    return _role_codes(user) if method == "jwt" else _declared_capability(scopes or [])


async def get_optional_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    """可选认证 —— 有 token 时返回用户，无 token 返回 None 不报错。"""
    try:
        return await get_current_user(request, credentials, db)
    except HTTPException:
        return None


def _subject_from_state(request: Request, user: User) -> RetrievalSubject:
    """从认证状态派生 RetrievalSubject：jwt → internal（全量），外部 → 凭证主体。"""
    method = getattr(request.state, "auth_method", "jwt")
    if method != "jwt":
        raw_id = getattr(request.state, "principal_id", None)
        principal_id = _uuid.UUID(raw_id) if raw_id else None
        return RetrievalSubject(kind=method, owner_user_id=user.id, principal_id=principal_id)
    return RetrievalSubject(kind="internal", owner_user_id=user.id, principal_id=None)


async def get_retrieval_subject(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> RetrievalSubject:
    """检索边界依赖 —— 从认证链（auth_method + principal_id）派生检索主体。

    复用 get_current_user（FastAPI 对相同子依赖缓存，认证仅执行一次），供
    检索出口判断站内全量 / 外部按授权集合隔离。
    """
    return _subject_from_state(request, current_user)


def get_user_roles(user: User) -> list[str]:
    """提取用户的全部角色名（去重，多角色不截断）。

    get_current_user 已 selectinload roles，此处同步遍历安全。
    SA（不继承 owner 角色）返回空列表。
    """
    roles: list[str] = []
    for role in getattr(user, "roles", None) or []:
        name = getattr(role, "name", role)
        if isinstance(name, str) and name not in roles:
            roles.append(name)
    return roles
