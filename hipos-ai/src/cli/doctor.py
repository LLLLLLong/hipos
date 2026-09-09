"""hipos doctor —— 本地环境自检（企业信任卖点，独立小项）。

与 main.py 的纯远程命令不同，doctor 面向"准备运行后端的环境"做体检：
依赖导入 / 配置（JWT、API key）/ LLM key 可达性 / DB 迁移对齐。

    cd hipos-ai && hipos doctor                 # 终端摘要
    hipos doctor --format json                  # 结构化结果（CI/脚本用）
    hipos doctor --format md                    # Markdown 报告

核心结果面为公开 collect_checks(url)，CLI 的 run(fmt) 与后端
GET /api/v1/settings/doctor（仅管理员）均组合它得到检查项。

顶层不 import 后端模块：src.core.config 在缺 JWT_SECRET_KEY 时实例化即抛
ValueError（config.py:94-105），须作为自检项捕获上报，而非让命令崩溃。
url 由调用方传入（CLI 读 DATABASE_URL、API 读 settings.resolved_database_url）。
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# src/cli/doctor.py → parents[2] = hipos-ai/（alembic.ini 所在目录）
BACKEND_DIR = Path(__file__).resolve().parents[2]

# PostgreSQL-only：无环境变量注入时回退到本地开发默认连接串
DEFAULT_DATABASE_URL = "postgresql+asyncpg://hipos:hipos@localhost:5432/hipos"

# 硬依赖：缺任一即无法启动后端；demo 依赖：缺则数据分析出图降级
REQUIRED_DEPS = [
    "fastapi", "uvicorn", "sqlalchemy", "pydantic", "pydantic_settings",
    "asyncpg", "alembic", "httpx", "openai", "bcrypt", "yaml",
]
OPTIONAL_DEPS = ["pandas", "matplotlib", "qdrant_client", "openpyxl"]

# 默认模型前缀 → 对应 API key 环境变量（用于 key 存在性与可达性判断）
KEY_ENV_BY_VENDOR = {
    "deepseek": "DEEPSEEK_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "claude": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gpt": "OPENAI_API_KEY",
}


def _importable(module: str) -> bool:
    """模块可导入即返回 True（importlib，避免逐个 try/except 样板）。"""
    try:
        importlib.import_module(module)
    except Exception:
        return False
    return True


def _default_vendor() -> tuple[str, str]:
    """按 LLM_DEFAULT_MODEL（默认 deepseek-v4-flash）推导 key 环境变量与 base url。"""
    model = os.environ.get("LLM_DEFAULT_MODEL", "deepseek-v4-flash").lower()
    for prefix, key_env in KEY_ENV_BY_VENDOR.items():
        if model.startswith(prefix):
            return key_env, model
    return "DEEPSEEK_API_KEY", model  # 未知前缀按默认 deepseek 兜底


def _mask(key: str) -> str:
    """密钥打码显示：仅保留首尾 4 位。"""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}…{key[-4:]}"


def _expected_head() -> tuple[str | None, str | None]:
    """离线读取迁移脚本链的期望 head（不连数据库）。"""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    try:
        return ScriptDirectory.from_config(cfg).get_current_head(), None
    except Exception as exc:  # noqa: BLE001 —— 自检需把任意失败转为可读结果
        return None, str(exc)


def _applied_revision(url: str) -> tuple[str | None, str | None]:
    """读取 DB 当前已应用的迁移版本号；空库/无表时返回 None + 说明。"""
    from sqlalchemy import text as sql_text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def _go() -> tuple[str | None, str | None]:
        engine = create_async_engine(url)
        try:
            async with engine.connect() as conn:
                row = (
                    await conn.execute(
                        sql_text("SELECT version_num FROM alembic_version")
                    )
                ).first()
            return (row[0] if row else None), None
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            if "no such table" in msg or "UndefinedTable" in msg:
                return None, "空库尚未迁移"
            return None, msg
        finally:
            await engine.dispose()

    try:
        return asyncio.run(_go())
    except Exception as exc:  # noqa: BLE001 —— 连接失败（PG 未起等）
        return None, str(exc)


def _probe_llm() -> tuple[bool, str]:
    """DeepSeek /models 可达性探测（默认模型即 deepseek，5s 超时）。"""
    key_env, _ = _default_vendor()
    key = os.environ.get(key_env, "")
    if not key:
        return False, "未配置 key，跳过可达性探测"
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    req = urllib.request.Request(
        f"{base}/models", headers={"Authorization": f"Bearer {key}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:  # noqa: S310 —— 用户可配 base url
            return resp.status == 200, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        return False, f"HTTP {exc.code}（key 无效或额度受限）"
    except Exception as exc:  # noqa: BLE001 —— 网络差异属环境而非配置错误
        return False, f"不可达（{type(exc).__name__}）"


def collect_checks(url: str) -> list[dict[str, Any]]:
    """聚合全部自检结果为有序列表（排序即输出顺序）。CLI 与 API 共享的结果面。

    Args:
        url: 数据库异步连接串（CLI 读 DATABASE_URL；API 用 settings.resolved_database_url）。

    Returns:
        有序 check 项，每项含 group/name/ok/detail；单项内部已捕获异常，不向上抛。
    """
    results: list[dict[str, Any]] = []

    # ── 依赖导入 ──
    missing_req = [m for m in REQUIRED_DEPS if not _importable(m)]
    results.append({
        "group": "依赖", "name": "核心依赖导入", "ok": not missing_req,
        "detail": "全部可导入" if not missing_req else f"缺失: {', '.join(missing_req)}",
    })
    missing_opt = [m for m in OPTIONAL_DEPS if not _importable(m)]
    if missing_opt:
        results.append({
            "group": "依赖", "name": "可选依赖（demo）", "ok": True,
            "detail": f"未装（不影响启动，仅数据分析降级）: {', '.join(missing_opt)}",
        })

    # ── 配置：settings 加载（含 JWT 校验）+ 默认厂商 key ──
    jwt_err: str | None = None
    try:
        from src.core.config import settings  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        jwt_err = str(exc)
    if jwt_err is None:
        jwt_ok = bool(settings.jwt_secret_key)
    else:
        jwt_ok = False
        jwt_err = "JWT_SECRET_KEY 未配置或不安全" if "JWT_SECRET_KEY" in jwt_err else jwt_err
    results.append({
        "group": "配置", "name": "配置加载（JWT 安全）", "ok": jwt_ok,
        "detail": "settings 正常加载" if jwt_ok else f"加载失败: {jwt_err}",
    })

    key_env, model = _default_vendor()
    key = os.environ.get(key_env, "")
    if key:
        results.append({
            "group": "配置", "name": f"API key（{model}）", "ok": True,
            "detail": f"{key_env}={_mask(key)}",
        })
    else:
        others = [e for e in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY")
                  if os.environ.get(e)]
        hint = "" if not others else f"（已配 {', '.join(others)}，可切 LLM_DEFAULT_MODEL）"
        results.append({
            "group": "配置", "name": f"API key（{model}）", "ok": False,
            "detail": f"缺 {key_env}{hint}",
        })

    # ── API key 可达性（仅 deepseek 默认路径探测）──
    if key and _default_vendor()[0] == "DEEPSEEK_API_KEY":
        ok, detail = _probe_llm()
        results.append({
            "group": "网络", "name": "DeepSeek /models 可达", "ok": ok,
            "detail": detail,
        })

    # ── DB 迁移对齐 ──
    head, head_err = _expected_head()
    applied, applied_note = _applied_revision(url)
    migrated_ok = bool(head and applied == head)
    detail = f"期望 head: {head}; 当前: {applied or applied_note or '无'}"
    if head_err:
        detail = f"迁移脚本读取失败: {head_err}"
    elif applied and head and applied != head:
        detail += " —— 落后/超前，运行 alembic upgrade head"
    elif not applied:
        detail += " —— 运行 alembic upgrade head"
    results.append({
        "group": "数据库", "name": "迁移对齐", "ok": migrated_ok, "detail": detail,
    })

    return results


def _fmt_json(results: list[dict[str, Any]]) -> str:
    """结构化 JSON 输出（含汇总）。"""
    fails = [r for r in results if not r["ok"]]
    return json.dumps({
        "backend_dir": str(BACKEND_DIR),
        "healthy": not fails,
        "checks": results,
    }, ensure_ascii=False, indent=2)


def _fmt_md(results: list[dict[str, Any]]) -> str:
    """Markdown 报告：按 group 分节，每项一行。"""
    lines = ["# hipos doctor 自检报告", ""]
    order: list[tuple[str, str]] = []
    for r in results:
        if (r["group"], r["name"]) not in order:
            order.append((r["group"], r["name"]))
    for group in dict.fromkeys(r["group"] for r in results):
        lines.append(f"## {group}")
        for r in results:
            if r["group"] != group:
                continue
            mark = "✅" if r["ok"] else "❌"
            lines.append(f"- {mark} **{r['name']}**：{r['detail']}")
        lines.append("")
    return "\n".join(lines)


def _fmt_text(results: list[dict[str, Any]]) -> str:
    """终端摘要：✓/✗/! 着色 + 末行结论。"""
    lines: list[str] = []
    for r in results:
        if r["ok"]:
            lines.append(f"  \033[32m✓\033[0m {r['name']}: {r['detail']}")
        else:
            lines.append(f"  \033[31m✗\033[0m {r['name']}: {r['detail']}")
    fails = [r for r in results if not r["ok"]]
    if not fails:
        lines.append("\n\033[32m环境就绪：依赖/配置/迁移全部通过\033[0m")
    else:
        lines.append(f"\n\033[31m发现 {len(fails)} 项待处理\033[0m —— 逐一修复后重跑 hipos doctor")
    return "\n".join(lines)


def run(fmt: str = "text") -> int:
    """执行自检并按格式输出；存在失败项返回 1（供 CI/脚本判断）。"""
    url = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
    results = collect_checks(url)
    if fmt == "json":
        print(_fmt_json(results))
    elif fmt == "md":
        print(_fmt_md(results))
    else:
        print(_fmt_text(results))
    return 0 if all(r["ok"] for r in results) else 1
