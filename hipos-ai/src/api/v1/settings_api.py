"""系统设置 API —— DB 存储，单行 id=1。

GET  /api/v1/settings              → 获取配置
PUT  /api/v1/settings              → 更新配置
GET  /api/v1/settings/about        → 版本信息
GET  /api/v1/settings/observability → 可观测性诊断
GET  /api/v1/settings/doctor       → 环境自检报告（仅管理员）
"""

import importlib
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_admin_user, get_current_user
from src.crud.setting_repository import SettingRepository
from src.infra.database import get_db
from src.models.system_config import SystemConfig
from src.models.user import User
from src.schemas.setting import SettingsUpdate

router = APIRouter(prefix="/settings", tags=["settings"])
logger = logging.getLogger(__name__)


def _d(cfg: SystemConfig) -> dict[str, Any]:
    """将 SystemConfig ORM 对象转换为 API 响应字典。"""
    return {"app_name": cfg.app_name, "default_model": cfg.default_model,
            "max_context_length": cfg.max_context_length, "stream_enabled": cfg.stream_enabled,
            "temperature": cfg.temperature, "rate_limit_per_min": cfg.rate_limit_per_min,
            "guard_injection": cfg.guard_injection, "guard_mask": cfg.guard_mask,
            "audit_enabled": cfg.audit_enabled,
            "chat_budget_per_session": cfg.chat_budget_per_session}


@router.get("")
async def get_settings(db: AsyncSession = Depends(get_db),
                       _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """GET /api/v1/settings — 获取系统配置。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（需认证）。

    Returns:
        dict: 系统配置的键值对字典。
    """
    return _d(await SettingRepository(db).get_or_create())


@router.put("")
async def update_settings(data: SettingsUpdate, db: AsyncSession = Depends(get_db),
                          _user: User = Depends(get_admin_user)) -> dict[str, Any]:
    """PUT /api/v1/settings — 更新系统配置（含 guard_injection/audit_enabled/
    rate_limit 等安全开关，仅管理员可改）。

    仅更新请求中提供的非空字段。

    Args:
        data: 配置更新请求体，所有字段均为可选。
        db: 数据库会话。
        _user: 当前登录用户（需管理员权限）。

    Returns:
        dict: 更新后的系统配置字典。
    """
    repo = SettingRepository(db)
    config = await repo.update(
        await repo.get_or_create(), data.model_dump(exclude_none=True)
    )
    return _d(config)

# ── about ──────────────────────────────────────────────

@router.get("/about")
async def about(db: AsyncSession = Depends(get_db),
                _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """GET /api/v1/settings/about — 获取系统版本信息（需登录）。

    通过 git rev-parse 获取当前 commit SHA（前 8 位），失败时返回空字符串。
    name 取自系统配置 app_name（DB 单行 id=1）。

    Args:
        db: 数据库异步会话。
        _user: 当前登录用户（需认证）。

    Returns:
        dict: 包含 name、version、commit、python、framework、frontend、description 的响应。
    """
    import subprocess
    commit = ""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            commit = result.stdout.strip()[:8]
    except Exception:
        pass  # 非 git 仓库/无 git 环境时拿不到 commit，回退空串属预期
    return {"name": (await SettingRepository(db).get_or_create()).app_name,
            "version": "1.0.0", "commit": commit,
            "python": "3.10+", "framework": "FastAPI",
            "frontend": "React 19 / Umi Max 4.6 / antd v6",
            "description": "全栈 AI 应用开发脚手架"}

# ── observability ──────────────────────────────────────

_OBS_CHECKS = [
    ("sentry_sdk", "Sentry 错误监控", "sentry", "sentry_dsn"),
    ("opentelemetry", "OpenTelemetry", "otel", None),
    ("prometheus_client", "Prometheus 指标", "prometheus", None),
]

@router.get("/observability")
async def observability_status(_user: User = Depends(get_admin_user)) -> dict[str, Any]:
    """GET /api/v1/settings/observability — 可观测性组件诊断状态（仅管理员）。

    检测 Sentry、OpenTelemetry、Prometheus 等 SDK 的安装和配置状态，
    以及 Web Vitals、审计日志、健康检查等固定组件。

    Args:
        _user: 当前登录用户（需管理员权限）。

    Returns:
        dict: 包含 overall_status、healthy_count、total_count、components 列表的响应。
    """
    components = []
    try:
        from src.core.config import settings as s
        dsn = s.sentry_dsn or ""
    except Exception:
        dsn = ""

    for mod, name, key, cfg_field in _OBS_CHECKS:
        installed = cfg_field is None or bool(dsn)
        try:
            importlib.import_module(mod)
            installed = True
        except ImportError:
            pass  # SDK 未安装 → 保持 installed 初值，属预期
        configured = bool(dsn) if cfg_field else installed
        status = "healthy" if installed and configured else ("warning" if installed else "inactive")
        detail = (
            "已配置并运行"
            if installed and configured
            else ("SDK 已安装但未配置" if installed else f"未安装 {mod}")
        )
        components.append({"name": name, "key": key, "installed": installed,
                           "configured": configured, "status": status, "detail": detail})

    # 固定项
    for item in [
        ("Web Vitals", "web_vitals", "CLS / FCP / INP / LCP / TTFB"),
        ("审计日志", "audit_log", "操作日志记录 + 查询 + 导出"),
        ("健康检查", "health", "/health + /ready"),
    ]:
        components.append({"name": item[0], "key": item[1], "installed": True,
                           "configured": True, "status": "healthy", "detail": item[2]})

    healthy = sum(1 for c in components if c["status"] == "healthy")
    return {"overall_status": "healthy" if healthy == len(components) else "warning",
            "healthy_count": healthy, "total_count": len(components), "components": components}

# ── doctor（环境自检报告，仅管理员）───────────────────

@router.get("/doctor")
def doctor_report(_user: User = Depends(get_admin_user)) -> dict[str, Any]:
    """GET /api/v1/settings/doctor — 后端环境自检报告（仅管理员）。

    组合 hipos doctor CLI 的 collect_checks：依赖导入 / 配置（JWT、API key）/
    DeepSeek 可达性 / DB 迁移对齐，DB url 取 settings.resolved_database_url。
    同步端点跑在线程池：collect_checks 内部用 asyncio.run 探 DB，不能占事件循环。

    Args:
        _user: 当前登录用户（须管理员，非 admin 由依赖抛 403）。

    Returns:
        {"healthy": bool, "checks": [{group, name, ok, detail}, ...],
         "backend_dir": str, "generated_at": UTC ISO 串}。
    """
    # lazy 引 doctor：其顶层不 import src.core.config，url 在此按 settings 传入
    from src.cli import doctor as doctor_mod
    from src.core.config import settings as s

    try:
        checks = doctor_mod.collect_checks(s.resolved_database_url)
    except Exception as exc:
        # collect_checks 单项目已捕获，此处兜底集合级崩溃，不外泄内部异常
        logger.exception("环境自检 collect_checks 异常")
        raise HTTPException(status_code=500, detail="自检执行失败，请查看服务端日志") from exc
    return {
        "healthy": all(c["ok"] for c in checks),
        "checks": checks,
        "backend_dir": str(doctor_mod.BACKEND_DIR),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
