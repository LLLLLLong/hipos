"""Pytest conftest — E2E 测试基础设施 + PostgreSQL 测试库保障。

E2E：确保后端健康后才运行，并复用 admin 登录。
单元/集成：确保共享 hipos_test 库存在（各测试文件 engine fixture 指向它，
文件开始时 drop_all + create_all 保证隔离）。
"""

import asyncio
import os
import time

import asyncpg
import httpx
import pytest

# JWT_SECRET_KEY 为启动硬性要求（≥32 字符），测试环境注入固定密钥
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

# 共享测试库：全部测试文件 drop_all+create_all 重建的 PostgreSQL 目标
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://hipos:hipos@localhost:5432/hipos_test",
)

# hipos_test 库维护连接（建库走 postgres 维护库，凭据同默认连接串）
_MAINT_USER = "hipos"
_MAINT_PASSWORD = "hipos"
_MAINT_HOST = "localhost"
_MAINT_PORT = 5432
_TEST_DB_NAME = "hipos_test"

BASE = "http://127.0.0.1:8500"


def _ensure_test_database() -> None:
    """幂等确保 hipos_test 库存在：不存在则连 postgres 维护库创建。

    CREATE DATABASE 不能参数化库名、也不能在事务块中执行 —— asyncpg 默认即
    autocommit 裸连接直发 SQL，符合要求；多进程并发时靠 DuplicateDatabase 兜底。
    """

    async def _go() -> None:
        conn = await asyncpg.connect(
            user=_MAINT_USER,
            password=_MAINT_PASSWORD,
            database="postgres",
            host=_MAINT_HOST,
            port=_MAINT_PORT,
        )
        try:
            exists = await conn.fetchval(
                "SELECT 1 FROM pg_database WHERE datname = $1", _TEST_DB_NAME
            )
            if not exists:
                await conn.execute(f"CREATE DATABASE {_TEST_DB_NAME}")
        except asyncpg.exceptions.DuplicateDatabaseError:
            pass  # 并发下他进程已建好，视为成功
        finally:
            await conn.close()

    asyncio.run(_go())


@pytest.fixture(scope="session", autouse=True)
def _prepare_test_db():
    """会话级 autouse：首个测试前确保共享 hipos_test 库存在。"""
    _ensure_test_database()


@pytest.fixture(scope="session")
def db_url() -> str:
    """共享测试库连接串：各测试文件 engine fixture 指向同一 hipos_test 库。"""
    return TEST_DATABASE_URL


def _wait_healthy(max_wait: int = 30) -> bool:
    """等待后端就绪，最多 max_wait 秒。"""
    for _ in range(max_wait):
        try:
            r = httpx.get(f"{BASE}/health", timeout=3)
            if r.status_code == 200 and r.json().get("status") == "ok":
                return True
        except Exception:
            pass
        time.sleep(1)
    return False


@pytest.fixture(scope="session")
def auth_headers():
    """会话级 fixture：登录一次，所有 E2E 测试共享同一个 token。"""
    if not _wait_healthy():
        pytest.exit("Backend server not healthy at http://127.0.0.1:8500", returncode=1)

    # 重试 3 次登录（处理 DB 延迟）
    for attempt in range(3):
        try:
            resp = httpx.post(
                f"{BASE}/api/v1/auth/login",
                json={"username": "admin", "password": "hipos"},
                timeout=10,
            )
            if resp.status_code == 200:
                # token 仅经 HttpOnly Cookie 下发
                token = resp.cookies.get("access_token")
                return {"Authorization": f"Bearer {token}"}
        except Exception:
            if attempt == 2:
                raise
        time.sleep(1)
    pytest.exit("Login failed after 3 attempts", returncode=1)
