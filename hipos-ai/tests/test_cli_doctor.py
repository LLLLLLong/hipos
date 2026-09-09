"""hipos doctor 自检逻辑测试 —— 全离线：hipos_test 库承载 alembic_version，monkeypatch 网络探测。"""

import asyncio
import json
import os

from sqlalchemy import text as sql_text
from sqlalchemy.ext.asyncio import create_async_engine

from src.cli import doctor

# 与 conftest 共享的测试库：doctor 对 alembic_version 的读写都发生在这里
TEST_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://hipos:hipos@localhost:5432/hipos_test",
)


def _make_db(version: str | None) -> str:
    """在 hipos_test 上重建 alembic_version 表（版本可空），返回 async URL。"""
    async def _go() -> None:
        engine = create_async_engine(TEST_URL)
        async with engine.begin() as conn:
            await conn.execute(sql_text("DROP TABLE IF EXISTS alembic_version"))
            await conn.execute(sql_text(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)"
            ))
            if version:
                await conn.execute(
                    sql_text("INSERT INTO alembic_version (version_num) VALUES (:v)"),
                    {"v": version},
                )
        await engine.dispose()

    asyncio.run(_go())
    return TEST_URL


def _env(monkeypatch, url: str) -> None:
    """配置一个"其余全绿"的环境：合法 JWT + deepseek key + tmp DB + 假探测。"""
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET_KEY", "x" * 40)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-doctortest12345678")
    monkeypatch.setenv("LLM_DEFAULT_MODEL", "deepseek-v4-flash")
    monkeypatch.setattr(doctor, "_probe_llm", lambda: (True, "HTTP 200"))


def test_doctor_healthy_when_db_at_head(monkeypatch):
    """DB 迁移到期望 head + key 可达 → 全部自检通过。"""
    head = doctor._expected_head()[0]
    assert head, "迁移脚本目录应能解析出 head"
    url = _make_db(head)
    _env(monkeypatch, url)

    results = doctor.collect_checks(url)
    assert all(r["ok"] for r in results)


def test_doctor_flags_migration_drift(monkeypatch):
    """DB 版本与期望 head 不一致 → 迁移对齐检查失败。"""
    url = _make_db("0000stale-revision")
    _env(monkeypatch, url)

    results = doctor.collect_checks(url)
    mig = [r for r in results if r["name"] == "迁移对齐"][0]
    assert mig["ok"] is False
    assert "alembic upgrade head" in mig["detail"]


def test_doctor_flags_missing_default_key(monkeypatch):
    """默认模型 key 缺失（无任何 key）→ API key 检查失败。"""
    url = _make_db(doctor._expected_head()[0])
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("JWT_SECRET_KEY", "x" * 40)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    results = doctor.collect_checks(url)
    key_check = [r for r in results if r["name"].startswith("API key")][0]
    assert key_check["ok"] is False
    assert "缺 DEEPSEEK_API_KEY" in key_check["detail"]


def test_doctor_json_and_md_formats(monkeypatch):
    """json/md 格式函数可输出且含检查项。"""
    url = _make_db(doctor._expected_head()[0])
    _env(monkeypatch, url)

    results = doctor.collect_checks(url)
    doc = json.loads(doctor._fmt_json(results))
    assert doc["healthy"] is True
    assert len(doc["checks"]) >= 3
    md = doctor._fmt_md(results)
    assert md.startswith("# hipos doctor")
    assert "核心依赖导入" in md
