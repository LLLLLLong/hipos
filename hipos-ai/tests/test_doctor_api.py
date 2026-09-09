"""GET /api/v1/settings/doctor（环境自检，仅管理员）端点契约测试。

- admin 放行：200，healthy + checks + backend_dir + generated_at 齐全
- 非 admin → 403（detail 权限不足）；未登录 → 401
- collect_checks 抛异常 → 500 固定文案，不外泄内部异常

共享 hipos_test PostgreSQL 库 + app.dependency_overrides[get_db]；monkeypatch
src.cli.doctor.collect_checks 屏蔽真实 DB/网络探测。
"""

import os
import re
import uuid

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.cli import doctor
from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.rbac import Role
from src.models.user import User

CANNED_OK = [
    {"group": "依赖", "name": "核心依赖导入", "ok": True, "detail": "全部可导入"},
    {"group": "配置", "name": "配置加载（JWT 安全）", "ok": True,
     "detail": "settings 正常加载"},
]
CANNED_FAIL = [
    {"group": "数据库", "name": "迁移对齐", "ok": False,
     "detail": "落后 —— 运行 alembic upgrade head"},
]


def _auth(user_id: str, roles: list[str] | None = None) -> dict:
    return {"Authorization": f"Bearer {create_token(user_id, roles or ['user'])}"}


@pytest_asyncio.fixture(scope="module")
async def engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="module")
async def seeded(engine):
    """admin（含 admin 角色）+ 普通 user，供放行 / 403 两态。"""
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    admin_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with maker() as db:
        admin = User(username="doctor_admin", email="da@hipos.ai",
                     hashed_password=hash_password("Hipos123!"), code="USR-DA", id=admin_id)
        admin.roles.append(Role(code="ADMIN", name="admin"))
        db.add(admin)
        db.add(User(username="doctor_user", email="du@hipos.ai",
                    hashed_password=hash_password("Hipos123!"), code="USR-DU", id=user_id))
        await db.commit()
    return {"admin": str(admin_id), "user": str(user_id)}


@pytest_asyncio.fixture(scope="module")
async def client(engine):
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async def override_get_db():
        async with maker() as db:
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.pop(get_db, None)


async def test_doctor_admin_healthy(client, seeded, monkeypatch):
    """admin 放行：healthy=True，checks 透传，backend_dir/generated_at 齐全。"""
    monkeypatch.setattr(doctor, "collect_checks", lambda url: CANNED_OK)
    r = await client.get("/api/v1/settings/doctor", headers=_auth(seeded["admin"], roles=["admin"]))
    assert r.status_code == 200
    body = r.json()
    assert body["healthy"] is True
    assert body["checks"] == CANNED_OK
    assert body["backend_dir"] == str(doctor.BACKEND_DIR)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", body["generated_at"])


async def test_doctor_admin_reports_failures(client, seeded, monkeypatch):
    """存在失败项 → healthy=False 且该项原样出现在 checks 中。"""
    monkeypatch.setattr(doctor, "collect_checks", lambda url: CANNED_FAIL)
    r = await client.get("/api/v1/settings/doctor", headers=_auth(seeded["admin"], roles=["admin"]))
    assert r.status_code == 200
    body = r.json()
    assert body["healthy"] is False
    assert body["checks"][0]["ok"] is False
    assert "alembic upgrade head" in body["checks"][0]["detail"]


async def test_doctor_non_admin_forbidden(client, seeded, monkeypatch):
    """普通用户 → 403（管理员专属端点）。"""
    monkeypatch.setattr(doctor, "collect_checks", lambda url: CANNED_OK)
    r = await client.get("/api/v1/settings/doctor", headers=_auth(seeded["user"]))
    assert r.status_code == 403
    assert r.json()["detail"] == "权限不足"


async def test_doctor_requires_auth(client):
    r = await client.get("/api/v1/settings/doctor")
    assert r.status_code == 401


async def test_doctor_collect_crash_returns_fixed_message(client, seeded, monkeypatch):
    """collect_checks 意外崩溃 → 500 固定文案，不把 str(exc) 回给客户端。"""
    def boom(url: str) -> list[dict]:
        # url 形参为对齐 collect_checks 签名（monkeypatch 目标），用不到
        raise RuntimeError("boom-detail-should-not-leak")
    monkeypatch.setattr(doctor, "collect_checks", boom)
    r = await client.get("/api/v1/settings/doctor", headers=_auth(seeded["admin"], roles=["admin"]))
    assert r.status_code == 500
    assert "boom-detail-should-not-leak" not in r.json()["detail"]
