"""交付强制改密闸单测 —— ASGITransport + 共享 hipos_test PG 库。

覆盖交付安全默认（P0#2b）：must_change_password=True 用户（seed 以默认口令建档）
首登须改密——
- 业务端点（require_permission/require_scope 保护面）在改密前一律 403
- /auth/me 报告 must_change_password=true（供前端引导跳改密页）
- change-password 成功即清标记，同 token 重访业务端点放行
- 未标记用户不受影响（对照）

通过 app.dependency_overrides 将 get_db 指向共享 hipos_test PG 库。
"""

import os

# conftest 已注入；此处再防御一次，保证本文件单独运行时 JWT 可用
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.rbac import Role, UserRole
from src.models.user import User

PASSWORD = "Hipos123!"


def _auth(user_id: str, roles: list[str]) -> dict:
    return {"Authorization": f"Bearer {create_token(user_id, roles)}"}


@pytest_asyncio.fixture(scope="session")
async def _engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="session")
async def users(_engine):
    """独立测试 DB：normal（无标记管理员，对照）/ must（强制改密管理员）。"""
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        admin_role = Role(name="admin", description="", code="ROL-ADMIN")
        db.add(admin_role)
        rows = {
            "normal": User(username="admin_normal", email="normal@hipos.ai",
                           hashed_password=hash_password(PASSWORD), code="USR-NORMAL",
                           must_change_password=False),
            "must": User(username="admin_must", email="must@hipos.ai",
                         hashed_password=hash_password(PASSWORD), code="USR-MUST",
                         must_change_password=True),
        }
        db.add_all(rows.values())
        await db.flush()
        for name in rows:
            db.add(UserRole(user_id=rows[name].id, role_id=admin_role.id))
        await db.commit()
    return {n: {"id": str(u.id)} for n, u in rows.items()}


@pytest_asyncio.fixture(scope="session")
async def client(_engine):
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)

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


# ── 被闸用户：改密前业务端点 403 ───────────────────────────

async def test_must_change_user_blocked_on_business_endpoint(client, users):
    r = await client.get("/api/v1/users", headers=_auth(users["must"]["id"], ["admin"]))
    assert r.status_code == 403
    assert "初始密码" in r.json().get("detail", "")


# ── 对照：无标记管理员照常访问 ─────────────────────────────

async def test_normal_admin_unaffected(client, users):
    r = await client.get("/api/v1/users", headers=_auth(users["normal"]["id"], ["admin"]))
    assert r.status_code == 200


# ── /auth/me 报告强制标记（前端据此跳改密页）────────────────

async def test_me_reports_must_change(client, users):
    r = await client.get("/api/v1/auth/me", headers=_auth(users["must"]["id"], ["admin"]))
    assert r.status_code == 200
    assert r.json()["must_change_password"] is True


# ── change-password 成功即清标记，重访放行 ─────────────────

async def test_change_password_clears_flag(client, users):
    headers = _auth(users["must"]["id"], ["admin"])
    r = await client.post("/api/v1/auth/change-password", headers=headers,
                          json={"old_password": PASSWORD, "new_password": "Hipos1234!"})
    assert r.status_code == 200

    assert (await client.get("/api/v1/users", headers=headers)).status_code == 200
    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.json()["must_change_password"] is False
