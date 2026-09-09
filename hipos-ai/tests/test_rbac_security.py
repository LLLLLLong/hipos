"""用户/权限模块安全单测 —— ASGITransport + 共享 hipos_test PG 库。

覆盖高危提权面：
- 非 admin 不可创建/导入 admin 角色用户、不可授予 admin 角色、不可操作 admin 用户
- list_users / 权限读端点需要 user:read，写端点需要 user:write
- 权限码格式约束（禁通配符、≤64）、admin 角色名不可创建/改名
- 非法 UUID → 404、重复邮箱 → 409、邮箱格式 → 422
- 自禁/自删保护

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
from src.models.rbac import Permission, Role, RolePermission, UserRole
from src.models.user import User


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
    """独立测试 DB：admin（全部权限）/ operator（user:read+user:write）/
    plain（user 角色无管理权限）。"""
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        perms = {c: Permission(code=c, description="", serial=f"PER-{c}")
                 for c in ("user:read", "user:write", "chat:read")}
        db.add_all(perms.values())
        roles = {
            "admin": Role(name="admin", description="", code="ROL-ADMIN"),
            "user": Role(name="user", description="", code="ROL-USER"),
            "operator": Role(name="operator", description="", code="ROL-OPERATOR"),
        }
        db.add_all(roles.values())
        rows = {
            "admin": User(username="admin", email="admin@hipos.ai",
                          hashed_password=hash_password("Hipos123!"), code="USR-ADMIN"),
            "operator": User(username="operator", email="op@hipos.ai",
                             hashed_password=hash_password("Hipos123!"), code="USR-OPERATOR"),
            "plain": User(username="plain", email="plain@hipos.ai",
                          hashed_password=hash_password("Hipos123!"), code="USR-PLAIN"),
        }
        db.add_all(rows.values())
        await db.flush()
        # 显式关联行，避免异步环境下 relationship 赋值触发 lazy-load
        role_perm = {
            "admin": list(perms.values()),
            "operator": [perms["user:read"], perms["user:write"]],
        }
        for role_name, p_list in role_perm.items():
            for p in p_list:
                db.add(RolePermission(role_id=roles[role_name].id, permission_id=p.id))
        for name, role in (("admin", "admin"), ("operator", "operator"), ("plain", "user")):
            db.add(UserRole(user_id=rows[name].id, role_id=roles[role].id))
        await db.commit()
    return {n: {"id": str(u.id), "email": u.email} for n, u in rows.items()}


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


# ── 读端点匿名 → 401 ──────────────────────────────────

async def test_anonymous_permission_read_401(client):
    for path in ("/api/v1/permissions", "/api/v1/permissions/roles", "/api/v1/permissions/summary",
                 "/api/v1/permissions/logs", "/api/v1/permissions/cache",
                 "/api/v1/users", "/api/v1/users/stats"):
        assert (await client.get(path)).status_code == 401, path


# ── list_users / user_stats 需 user:read ───────────────

async def test_plain_user_cannot_list_users(client, users):
    r = await client.get("/api/v1/users", headers=_auth(users["plain"]["id"], ["user"]))
    assert r.status_code == 403


async def test_plain_user_cannot_stats(client, users):
    r = await client.get("/api/v1/users/stats", headers=_auth(users["plain"]["id"], ["user"]))
    assert r.status_code == 403


async def test_operator_can_list_users(client, users):
    r = await client.get("/api/v1/users", headers=_auth(users["operator"]["id"], ["operator"]))
    assert r.status_code == 200


# ── 非 admin 创建/导入 admin 角色 → 403 ────────────────

async def test_operator_create_user_with_admin_role_403(client, users):
    r = await client.post("/api/v1/users", headers=_auth(users["operator"]["id"], ["operator"]),
                          json={"username": "hacker", "email": "hacker@x.com",
                                "password": "Hipos123!", "role": "admin"})
    assert r.status_code == 403


async def test_operator_import_admin_role_403(client, users):
    r = await client.post(
        "/api/v1/users/import",
        headers=_auth(users["operator"]["id"], ["operator"]),
        json={"users": [{"username": "imp-hack", "email": "ih@x.com",
                         "password": "Hipos123!", "role": "admin"}]},
    )
    assert r.status_code == 403


async def test_operator_create_normal_user_201(client, users):
    r = await client.post("/api/v1/users", headers=_auth(users["operator"]["id"], ["operator"]),
                          json={"username": "normal-user", "email": "nu@x.com",
                                "password": "Hipos123!", "role": "user"})
    assert r.status_code == 201


async def test_admin_can_grant_admin_role(client, users):
    r = await client.post("/api/v1/users", headers=_auth(users["admin"]["id"], ["admin"]),
                          json={"username": "admin2", "email": "a2@hipos.ai",
                                "password": "Hipos123!", "role": "admin"})
    assert r.status_code == 201


# ── 操作 admin 用户 → 403 ───────────────────────────

async def test_update_admin_user_403(client, users):
    r = await client.put(f"/api/v1/users/{users['admin']['id']}",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"is_active": False})
    assert r.status_code == 403


async def test_reset_admin_password_403(client, users):
    r = await client.post(f"/api/v1/users/{users['admin']['id']}/reset-password",
                          headers=_auth(users["operator"]["id"], ["operator"]),
                          json={"password": "Hipos1234!"})
    assert r.status_code == 403


async def test_delete_admin_user_403(client, users):
    r = await client.delete(f"/api/v1/users/{users['admin']['id']}",
                            headers=_auth(users["operator"]["id"], ["operator"]))
    assert r.status_code == 403


# ── assign_roles：授予 admin → 403 / 目标 admin → 403 ──

async def test_assign_admin_role_by_operator_403(client, users):
    r = await client.put(f"/api/v1/users/{users['plain']['id']}/roles",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"roles": ["admin"]})
    assert r.status_code == 403


async def test_assign_roles_on_admin_user_403(client, users):
    r = await client.put(f"/api/v1/users/{users['admin']['id']}/roles",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"roles": ["user"]})
    assert r.status_code == 403


async def test_assign_roles_normal_200(client, users):
    r = await client.put(f"/api/v1/users/{users['plain']['id']}/roles",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"roles": ["user"]})
    assert r.status_code == 200
    assert r.json()["roles"] == ["user"]


# ── 写端点需 user:write ────────────────────────────────

async def test_plain_user_cannot_create_role(client, users):
    r = await client.post(
        "/api/v1/permissions/roles",
        headers=_auth(users["plain"]["id"], ["user"]),
        json={"name": "hack-role", "permissions": []},
    )
    assert r.status_code == 403


async def test_operator_can_read_permission_matrix(client, users):
    r = await client.get(
        "/api/v1/permissions",
        headers=_auth(users["operator"]["id"], ["operator"]),
    )
    assert r.status_code == 200


# ── admin 角色名与权限码格式 ───────────────────────

async def test_create_role_named_admin_400(client, users):
    r = await client.post(
        "/api/v1/permissions/roles",
        headers=_auth(users["operator"]["id"], ["operator"]),
        json={"name": "admin", "permissions": []},
    )
    assert r.status_code == 400


async def test_rename_role_to_admin_400(client, users):
    h = _auth(users["operator"]["id"], ["operator"])
    r = await client.post("/api/v1/permissions/roles", headers=h,
                          json={"name": "temp-role", "permissions": []})
    assert r.status_code == 201
    r = await client.put(f"/api/v1/permissions/roles/{r.json()['id']}", headers=h,
                         json={"name": "admin", "permissions": []})
    assert r.status_code == 400


async def test_permission_code_wildcard_400(client, users):
    r = await client.post(
        "/api/v1/permissions/roles",
        headers=_auth(users["operator"]["id"], ["operator"]),
        json={"name": "wild-role", "permissions": ["*:*"]},
    )
    assert r.status_code == 400


async def test_permission_code_too_long_400(client, users):
    r = await client.post(
        "/api/v1/permissions/roles",
        headers=_auth(users["operator"]["id"], ["operator"]),
        json={"name": "long-role", "permissions": ["a" * 30 + ":" + "b" * 40]},
    )
    assert r.status_code == 400


# ── 非法 UUID → 404 ────────────────────────────────────

async def test_invalid_user_uuid_404(client, users):
    r = await client.put("/api/v1/users/not-a-uuid",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"full_name": "x"})
    assert r.status_code == 404


async def test_invalid_role_uuid_404(client, users):
    r = await client.put("/api/v1/permissions/roles/not-a-uuid",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"name": "x", "permissions": []})
    assert r.status_code == 404


# ── email 唯一性 / 格式 ───────────────────────────────────

async def test_duplicate_email_409(client, users):
    r = await client.post("/api/v1/users", headers=_auth(users["operator"]["id"], ["operator"]),
                          json={"username": "dup-email", "email": users["plain"]["email"],
                                "password": "Hipos123!"})
    assert r.status_code == 409


async def test_bad_email_422(client, users):
    r = await client.post(
        "/api/v1/users/import",
        headers=_auth(users["operator"]["id"], ["operator"]),
        json={"users": [{"username": "bad-mail", "email": "not-an-email",
                         "password": "Hipos123!"}]},
    )
    assert r.status_code == 422


# ── 自禁/自删保护 ─────────────────────────────────────────

async def test_delete_self_403(client, users):
    r = await client.delete(f"/api/v1/users/{users['operator']['id']}",
                            headers=_auth(users["operator"]["id"], ["operator"]))
    assert r.status_code == 403


async def test_disable_self_400(client, users):
    r = await client.put(f"/api/v1/users/{users['operator']['id']}",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"is_active": False})
    assert r.status_code == 400


# ── 回归：update_user / assign_roles 响应含最新 roles ──────

async def test_update_user_returns_roles(client, users):
    r = await client.put(f"/api/v1/users/{users['plain']['id']}",
                         headers=_auth(users["operator"]["id"], ["operator"]),
                         json={"full_name": "普通用户"})
    assert r.status_code == 200
    assert r.json()["full_name"] == "普通用户"
    assert "roles" in r.json()
