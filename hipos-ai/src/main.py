"""hipos AI 脚手架 —— FastAPI 应用入口。"""

import asyncio
import logging
import time
import traceback
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from src.api.v1.router import api_v1_router
from src.core.config import settings
from src.core.observability import ObservabilityMiddleware, observability_stats
from src.core.response import validation_exception_handler
from src.core.upload_config import UPLOAD_DIR

_started_at = time.time()


async def _cleanup_orphan_uploads() -> None:
    """启动时清理 uploads 孤儿文件：无未删除文档引用 且 超 TTL(24h) 即删。

    知识库文件有 DB 记录（is_deleted=False）天然豁免；软删除文档的文件无引用，
    超时后成为孤儿被清理。失败只记日志，不阻断启动。
    """
    try:
        from sqlalchemy import select

        from src.core.upload_config import ORPHAN_TTL_HOURS
        from src.infra.database import AsyncSessionLocal
        from src.models.document import Document

        async with AsyncSessionLocal() as db:
            rows = (await db.execute(
                select(Document.file_path).where(Document.is_deleted.is_(False))
            )).scalars().all()
        referenced = {p for p in rows if p}
        cutoff = time.time() - ORPHAN_TTL_HOURS * 3600
        for fp in UPLOAD_DIR.iterdir():
            if not fp.is_file() or fp.name in referenced:
                continue
            if fp.stat().st_mtime < cutoff:
                fp.unlink(missing_ok=True)
                logging.getLogger("src").warning("清理孤儿上传文件: %s", fp.name)
    except Exception as exc:
        # DB 未就绪等失败只记简短 warning，不刷完整堆栈（语义：不阻断启动）
        logging.getLogger("src").warning("孤儿上传文件清理失败（不阻断启动）: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """应用生命周期：启动清理孤儿文件 + 后台定时扫描任务，关闭时一并取消。"""
    await _cleanup_orphan_uploads()

    from src.services.sla_service import sla_check_loop
    from src.services.workflow_runtime_service import (
        callback_dispatch_loop,
        callback_timeout_loop,
    )
    from src.services.workflow_trigger_service import schedule_loop

    tasks = [
        asyncio.create_task(schedule_loop()),
        asyncio.create_task(sla_check_loop()),
        asyncio.create_task(callback_dispatch_loop()),
        asyncio.create_task(callback_timeout_loop()),
    ]
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="hipos AI",
    description="全栈 AI 应用开发脚手架 API",
    version="0.1.0",
    docs_url="/docs",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# 可观测性中间件（CORS 之前）
app.add_middleware(ObservabilityMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.app_cors_origins.split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_v1_router)
# handler 签名 exc 为子类，Starlette 期望基类
app.add_exception_handler(RequestValidationError, validation_exception_handler)  # type: ignore[arg-type]


# ── /api/currentUser ──────────────────────────────────────
# Umi Max 用来获取当前登录用户信息，复用 /api/v1/auth/me

@app.get("/api/currentUser")
async def api_current_user(request: Request) -> JSONResponse:
    """返回当前登录用户信息（Umi Max 用），未登录返回 isLogin=False。

    从 access_token cookie 或 Authorization 头取 token，解码后加载用户，
    返回 name/access/permissions/roles；token 无效或用户不存在/停用均视为未登录。
    """
    try:
        # Try to get user from JWT cookie/header (copied from deps.get_current_user)
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        from src.core.security import decode_token
        from src.infra.database import AsyncSessionLocal
        from src.models.rbac import Role
        from src.models.user import User

        token = (
            request.cookies.get("access_token")
            or request.headers.get("Authorization", "").removeprefix("Bearer ")
        )
        if not token:
            return JSONResponse({"success": True, "data": {"isLogin": False}})

        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            return JSONResponse({"success": True, "data": {"isLogin": False}})

        async with AsyncSessionLocal() as db:
            from uuid import UUID
            result = await db.execute(
                select(User).options(
                    selectinload(User.roles).selectinload(Role.permissions)
                ).where(User.id == UUID(user_id))
            )
            user = result.scalar_one_or_none()
            # 用户不存在或已禁用时视为未登录
            if not user or not user.is_active:
                return JSONResponse({"success": True, "data": {"isLogin": False}})

            role_names = [r.name for r in user.roles] if user.roles else []
            perm_codes = list({p.code for r in (user.roles or []) for p in (r.permissions or [])})

            return JSONResponse({
                "success": True,
                "data": {
                    "name": user.full_name or user.username,
                    "access": "admin" if "admin" in role_names else "user",
                    "permissions": perm_codes,
                    "roles": role_names,
                    # 交付强制首登改密：True 时前端自动弹改密并引导，改密前业务端点被拦
                    "must_change_password": bool(user.must_change_password),
                },
            })
    except Exception:
        # 启动引导端点的兜底：token 无效/DB 异常统一视为未登录（Umi 展示登录页），静默属预期
        return JSONResponse({"success": True, "data": {"isLogin": False}})



# ── 全局 500 异常处理 ─────────────────────────────────────

@app.exception_handler(Exception)
async def global_500_handler(request: Request, exc: Exception) -> JSONResponse:
    """全局兜底异常处理 —— 统一返回 500 + trace_id。

    调试模式（app_debug）回显异常详情，否则返回固定文案；
    完整堆栈只写服务端日志，不回显给前端。
    """
    trace_id = str(uuid.uuid4())[:8]
    detail = str(exc) if settings.app_debug else "服务器内部错误"
    import logging
    logger = logging.getLogger("src")
    logger.error(
        "trace_id=%s path=%s error=%s\n%s",
        trace_id, request.url.path, str(exc), traceback.format_exc()[:500],
    )
    return JSONResponse(
        status_code=500,
        content={"code": 10006, "message": detail, "data": None, "trace_id": trace_id},
    )

class _SecureStaticFiles(StaticFiles):
    """给 /uploads 静态响应加安全头：防存储型 XSS 同源直出执行。

    白名单已剔除 html/htm/svg/json，nosniff/CSP 是纵深防御——
    即便未来白名单回加 web 类型，浏览器也不会按声明的类型执行脚本。
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        """静态文件响应追加安全头，防存储型 XSS 同源直出执行。

        Args:
            path: 请求的文件路径。
            scope: ASGI 作用域。

        Returns:
            Response: 追加 nosniff / DENY / sandbox 头后的静态响应。
        """
        response = await super().get_response(path, scope)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "sandbox"
        return response


# 静态文件：上传文件访问
app.mount("/uploads", _SecureStaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


# ── 可观测性端点 ──────────────────────────────────────────


@app.get("/observability", tags=["system"])
async def get_observability() -> dict[str, Any]:
    """返回可观测性摘要（延迟/错误/最近请求），并填充运行时长。"""
    stats = await observability_stats()
    stats["uptime_seconds"] = int(time.time() - _started_at)
    return stats

# ── 健康检查 ──────────────────────────────────────────────


@app.get("/health", tags=["system"])
async def health_check() -> dict[str, str]:
    """存活检查：服务进程是否运行。"""
    return {"status": "ok"}


@app.get("/health/full", tags=["system"])
async def health_full() -> dict[str, Any]:
    """全栈健康检查 —— DB + LLM + 缓存。

    对外返回固定状态 + trace_id，异常详情只写服务端日志，不回显 str(exc)。
    """
    import logging

    logger = logging.getLogger("src")
    result: dict[str, Any] = {"status": "healthy", "services": {},
                              "trace_id": str(uuid.uuid4())[:8]}

    # DB
    try:
        from sqlalchemy import text
        async with __import__("src.infra.database", fromlist=["engine"]).engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        result["services"]["database"] = "connected"
    except Exception:
        logger.exception("health/full database check failed trace_id=%s", result["trace_id"])
        result["status"] = "degraded"
        result["services"]["database"] = "error"

    # LLM
    try:
        from src.gateway.llm import get_gateway
        g = get_gateway()
        r = await g.generate(messages=[{"role":"user","content":"ping"}], max_tokens=5)
        result["services"]["llm"] = "ok" if r.get("content") else "empty_response"
    except Exception:
        logger.exception("health/full llm check failed trace_id=%s", result["trace_id"])
        result["status"] = "degraded"
        result["services"]["llm"] = "error"

    return result


@app.get("/ready", tags=["system"])
async def readiness_check() -> dict[str, str]:
    """就绪检查：数据库等依赖是否可用。

    对外返回固定状态，异常详情只写服务端日志，不回显 str(exc)。
    """
    import logging

    try:
        from sqlalchemy import text

        from src.infra.database import engine

        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return {"status": "ready", "database": "connected"}
    except Exception:
        logging.getLogger("src").exception("readiness check failed")
        return {"status": "not_ready", "database": "error"}


# ── 根路由 ────────────────────────────────────────────────


@app.get("/", tags=["system"])
async def root() -> dict[str, str]:
    """根路由 —— 返回服务基本信息与 API 文档入口。"""
    return {
        "name": "hipos AI",
        "version": "0.1.0",
        "docs": "/docs",
    }
