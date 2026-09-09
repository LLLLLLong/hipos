"""认证 API。

POST /api/v1/auth/register — 注册（IP 限流，重复用户名/邮箱返回模糊提示）
POST /api/v1/auth/login    — 登录（失败限流锁定；token 仅经 HttpOnly Cookie 下发）
POST /api/v1/auth/refresh  — 刷新 token（DB 一次性消费 + 轮换）
POST /api/v1/auth/logout   — 登出（吊销当前 access jti + refresh token）
POST /api/v1/auth/change-password — 修改密码（吊销该用户其余 token）
GET  /api/v1/auth/me       — 当前用户
"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.api.deps import get_current_user
from src.core.audit import log_audit
from src.core.auth_rate_limit import (
    LOCKOUT_MINUTES,
    MAX_LOGIN_FAILURES,
    REFRESH_MAX_FAILURES,
    REFRESH_WINDOW_MINUTES,
    REGISTER_MAX_ATTEMPTS,
    REGISTER_WINDOW_MINUTES,
    clear_attempts,
    is_locked,
    record_failure,
)
from src.core.codegen import generate_biz_code
from src.core.config import settings
from src.core.security import (
    create_token,
    decode_token,
    hash_password,
    verify_password,
)
from src.core.token_blacklist import blacklist
from src.core.token_refresh import (
    consume_refresh_token,
    create_refresh_token,
    revoke_one_token,
    revoke_user_tokens,
)
from src.infra.database import get_db
from src.models.rbac import Role
from src.models.user import User
from src.schemas.auth import (
    AuthResponse,
    ChangePasswordRequest,
    LoginRequest,
    RegisterRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE_AGE = 86400
REFRESH_COOKIE_AGE = 7 * COOKIE_AGE
# 用户不存在时也执行一次 bcrypt 比对，均衡响应时延，防账号枚举
_DUMMY_HASH = hash_password("timing-equalizer-dummy-password")


def _user_roles(user: User) -> dict[str, Any]:
    """提取用户角色名和权限码。"""
    role_names = [r.name for r in (user.roles or [])]
    perms = list({p.code for r in (user.roles or []) for p in (r.permissions or []) if p})
    return {"roles": role_names, "permissions": perms}


def _set_auth_cookies(response: Response, access_token: str, refresh_token: str,
                      remember: bool = True) -> None:
    """下发 HttpOnly Cookie；生产环境强制 secure + samesite=strict。

    remember=False（未勾"记住我"）时 max_age=None，Cookie 降为会话级，关浏览器即失效。
    """
    secure = settings.app_env == "production"
    same_site: Literal["lax", "strict"] = "strict" if secure else "lax"
    access_max_age = COOKIE_AGE if remember else None
    refresh_max_age = REFRESH_COOKIE_AGE if remember else None
    response.set_cookie("access_token", access_token, httponly=True, max_age=access_max_age,
                        samesite=same_site, secure=secure)
    response.set_cookie("refresh_token", refresh_token, httponly=True, max_age=refresh_max_age,
                        samesite=same_site, secure=secure, path="/api/v1/auth")


def _clear_auth_cookies(response: Response) -> None:
    """清除 access/refresh Cookie。"""
    response.delete_cookie("access_token")
    response.delete_cookie("refresh_token", path="/api/v1/auth")


def _client_ip(request: Request) -> str:
    """获取客户端 IP（取不到时回退 'unknown'）。"""
    return request.client.host if request.client else "unknown"


def _blacklist_current_access(request: Request) -> None:
    """将当前请求携带的 access token 的 jti 加入黑名单（登出/改密）。"""
    access = request.cookies.get("access_token")
    if not access:
        return
    try:
        jti = decode_token(access).get("jti")
    except Exception:
        return  # token 无效/过期时无 jti 可拉黑，静默跳过属预期
    if jti:
        blacklist(jti)


@router.post("/register", response_model=AuthResponse, status_code=201)
async def register(
    data: RegisterRequest, req: Request, db: AsyncSession = Depends(get_db),
) -> AuthResponse:
    """POST /api/v1/auth/register — 注册新用户（按 IP 限流，防批量注册）。

    用户名/邮箱重复统一返回模糊 400，不区分已存在的是用户名还是邮箱。
    """
    ip_key = f"register_ip:{_client_ip(req)}"
    if await is_locked(db, ip_key):
        raise HTTPException(status_code=429, detail="注册过于频繁，请稍后再试")
    await record_failure(db, ip_key, REGISTER_MAX_ATTEMPTS, REGISTER_WINDOW_MINUTES)

    if (await db.execute(
        select(User).where((User.username == data.username) | (User.email == data.email))
    )).scalar_one_or_none():
        raise HTTPException(status_code=400, detail="注册失败，请检查信息")

    default_role = (await db.execute(select(Role).where(Role.name == "user"))).scalar_one_or_none()

    user = User(username=data.username, email=data.email,
                hashed_password=hash_password(data.password), full_name=data.full_name,
                code=generate_biz_code("USR"))
    if default_role:
        user.roles = [default_role]
    db.add(user)
    await db.flush()

    # 一次查询加载 roles + permissions
    reloaded = (await db.execute(
        select(User).options(
            selectinload(User.roles).selectinload(Role.permissions)
        ).where(User.id == user.id)
    )).scalar_one()
    info = _user_roles(reloaded)

    await log_audit(db, user_id=user.id, action="register", resource="user",
                    resource_id=str(user.id), ip_address=_client_ip(req))
    return AuthResponse(user_id=str(user.id), username=user.username,
                        email=user.email, full_name=user.full_name, **info)


@router.post("/login", response_model=AuthResponse)
async def login(data: LoginRequest, request: Request, response: Response,
                db: AsyncSession = Depends(get_db)) -> AuthResponse:
    """POST /api/v1/auth/login — 用户登录（连续失败 5 次/15 分钟锁定）。

    验证用户名密码，成功后设置 access_token 和 refresh_token HttpOnly Cookie，
    记录审计日志。token 不再放入响应体，仅经 Cookie 下发。

    Args:
        data: 登录请求体（username、password）。
        request: FastAPI Request 对象（用于获取客户端 IP）。
        response: FastAPI Response 对象（用于设置 Cookie）。
        db: 数据库会话。

    Returns:
        AuthResponse: 登录成功的用户信息（含角色和权限）。
    """
    ip = _client_ip(request)
    user_key = f"login_user:{data.username}"
    ip_key = f"login_ip:{ip}"
    if await is_locked(db, user_key) or await is_locked(db, ip_key):
        raise HTTPException(status_code=429, detail="登录尝试次数过多，请稍后再试")

    user = (await db.execute(
        select(User).options(selectinload(User.roles).selectinload(Role.permissions))
        .where(User.username == data.username)
    )).scalar_one_or_none()

    if not user:
        verify_password(data.password, _DUMMY_HASH)  # 时延均衡，防枚举
    if not user or not verify_password(data.password, user.hashed_password):
        await record_failure(db, user_key, MAX_LOGIN_FAILURES, LOCKOUT_MINUTES)
        await record_failure(db, ip_key, MAX_LOGIN_FAILURES, LOCKOUT_MINUTES)
        await log_audit(db, user_id=None, action="login_failed", resource="auth",
                        detail=f"username={data.username}", ip_address=ip, status="denied")
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="账号已禁用")

    await clear_attempts(db, user_key)
    await clear_attempts(db, ip_key)

    info = _user_roles(user)
    access = create_token(str(user.id), info["roles"])
    refresh = await create_refresh_token(db, str(user.id))
    _set_auth_cookies(response, access, refresh, remember=data.remember)

    await log_audit(db, user_id=user.id, action="login", resource="auth", ip_address=ip)
    return AuthResponse(user_id=str(user.id), username=user.username,
                        email=user.email, full_name=user.full_name,
                        must_change_password=bool(user.must_change_password), **info)


@router.post("/refresh")
async def refresh_token(
    request: Request, response: Response, db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """POST /api/v1/auth/refresh — 刷新 access_token（DB 一次性消费 + 轮换）。

    从 Cookie 或请求体中获取 refresh_token，消费成功后签发新 token 对并更新 Cookie。
    失败按 IP 限流。
    """
    ip_key = f"refresh_ip:{_client_ip(request)}"
    refresh = request.cookies.get("refresh_token")
    if not refresh:
        try:
            body = await request.json()
            refresh = body.get("refresh_token", "")
        except Exception:
            pass  # 请求体缺失/非 JSON 时按无 body token 处理，回退 Cookie 路径
    if not refresh:
        raise HTTPException(status_code=401, detail="缺少 refresh_token")
    if await is_locked(db, ip_key):
        raise HTTPException(status_code=429, detail="刷新过于频繁，请稍后再试")

    result = await consume_refresh_token(db, refresh)
    if not result:
        await record_failure(db, ip_key, REFRESH_MAX_FAILURES, REFRESH_WINDOW_MINUTES)
        raise HTTPException(status_code=401, detail="refresh_token 无效或已过期")

    new_access, new_refresh, user = result
    info = _user_roles(user)
    _set_auth_cookies(response, new_access, new_refresh)
    return {"user_id": str(user.id), "username": user.username,
            "must_change_password": bool(user.must_change_password), **info}


@router.post("/logout")
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db),
                 user: User = Depends(get_current_user)) -> dict[str, bool]:
    """POST /api/v1/auth/logout — 登出：吊销当前 access token（jti 黑名单）与 refresh token。"""
    _blacklist_current_access(request)
    refresh = request.cookies.get("refresh_token")
    if refresh:
        await revoke_one_token(db, refresh)
    _clear_auth_cookies(response)
    await log_audit(
        db, user_id=user.id, action="logout", resource="auth",
        ip_address=_client_ip(request),
    )
    return {"logout": True}


@router.post("/change-password")
async def change_password(data: ChangePasswordRequest, request: Request, response: Response,
                          db: AsyncSession = Depends(get_db),
                          user: User = Depends(get_current_user)) -> dict[str, bool]:
    """POST /api/v1/auth/change-password — 修改密码（验证旧密码 + 复杂度校验）。

    成功后吊销该用户其余已签发 token：当前 access 加入黑名单、全部 refresh token 置吊销。
    """
    if not verify_password(data.old_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="旧密码错误")
    user.hashed_password = hash_password(data.new_password)
    user.must_change_password = False  # 改密成功即解除强制标记
    await db.flush()

    _blacklist_current_access(request)
    await revoke_user_tokens(db, user.id)
    _clear_auth_cookies(response)
    await log_audit(db, user_id=user.id, action="change_password", resource="auth",
                    ip_address=_client_ip(request))
    return {"changed": True}


@router.get("/me", response_model=AuthResponse)
async def me(current_user: User = Depends(get_current_user)) -> AuthResponse:
    """GET /api/v1/auth/me — 获取当前登录用户信息。

    Args:
        current_user: 通过 JWT 认证注入的当前用户。

    Returns:
        AuthResponse: 当前用户的完整信息（含角色和权限）。
    """
    return AuthResponse(user_id=str(current_user.id), username=current_user.username,
                        email=current_user.email, full_name=current_user.full_name,
                        must_change_password=bool(current_user.must_change_password),
                        **_user_roles(current_user))
