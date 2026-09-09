"""Core 线 E2E 集成测试 — 覆盖登录 → 对话 → Agent → RAG。

运行前确保后端已启动：
    cd hipos && .venv/Scripts/uvicorn src.main:app --host 127.0.0.1 --port 8500
CI 无服务器时整个文件自动跳过（不阻塞 pytest 门禁）。
"""

import httpx
import pytest

BASE = "http://127.0.0.1:8500"


def _server_ready() -> bool:
    """后端未启动时跳过整个 E2E 文件（本地需先起服务器，CI 无服务器自动跳过）。"""
    try:
        r = httpx.get(f"{BASE}/health", timeout=3)
        return r.status_code == 200
    except httpx.HTTPError:
        return False


if not _server_ready():
    pytest.skip(f"后端未启动（{BASE}），跳过 E2E 集成测试", allow_module_level=True)


# ── 系统端点 ────────────────────────────────────────────

def test_health():
    r = httpx.get(f"{BASE}/health", timeout=5)
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_observability():
    r = httpx.get(f"{BASE}/observability", timeout=5)
    assert r.status_code == 200
    assert "latency" in r.json()


# ── 认证 ────────────────────────────────────────────────

def test_me(auth_headers):
    r = httpx.get(f"{BASE}/api/v1/auth/me", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    assert r.json()["username"] == "admin"


def test_unauthorized():
    r = httpx.get(f"{BASE}/api/v1/auth/me", timeout=5)
    assert r.status_code == 401


def test_login_remember_persistent_cookie():
    """勾选"记住我"：access Cookie 带 Max-Age（持久，关浏览器不失效）。"""
    r = httpx.post(f"{BASE}/api/v1/auth/login", timeout=5,
                   json={"username": "admin", "password": "hipos", "remember": True})
    assert r.status_code == 200
    set_cookies = r.headers.get_list("set-cookie")
    access = next(c for c in set_cookies if c.startswith("access_token="))
    assert "Max-Age=" in access


def test_login_session_cookie_without_remember():
    """不勾"记住我"：access Cookie 无 Max-Age/Expires（会话级，关浏览器即失效）。"""
    r = httpx.post(f"{BASE}/api/v1/auth/login", timeout=5,
                   json={"username": "admin", "password": "hipos", "remember": False})
    assert r.status_code == 200
    set_cookies = r.headers.get_list("set-cookie")
    access = next(c for c in set_cookies if c.startswith("access_token="))
    assert "Max-Age=" not in access and "Expires=" not in access


# ── Chat ────────────────────────────────────────────────

def test_chat_generate(auth_headers):
    # v4 两档思考默认开启：思维链吃 tokens。走默认档 v4-flash + 足够 max_tokens(1500)，
    # 容忍思考段存在；本用例只验证 generate 端到端算术正确，不验证无思考快档
    r = httpx.post(f"{BASE}/api/v1/chat/generate", headers=auth_headers, timeout=30, json={
        "messages": [{"role": "user", "content": "1+1=?"}],
        "model": "deepseek-v4-flash", "max_tokens": 1500,
    })
    assert r.status_code == 200
    assert "2" in r.json().get("content", "")


# ── Conversations ────────────────────────────────────────

def test_conversations_crud(auth_headers):
    r = httpx.post(
        f"{BASE}/api/v1/conversations",
        headers=auth_headers, timeout=5,
        json={"title": "E2E Test"},
    )
    assert r.status_code == 201
    conv_id = r.json()["id"]

    r = httpx.get(f"{BASE}/api/v1/conversations", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    assert any(c["title"] == "E2E Test" for c in r.json())

    r = httpx.get(
        f"{BASE}/api/v1/conversations/{conv_id}/messages",
        headers=auth_headers, timeout=5,
    )
    assert r.status_code == 200
    assert len(r.json()) == 0

    r = httpx.delete(f"{BASE}/api/v1/conversations/{conv_id}", headers=auth_headers, timeout=5)
    assert r.status_code == 204


# ── Agent ────────────────────────────────────────────────

def test_agent_tools(auth_headers):
    r = httpx.get(f"{BASE}/api/v1/agent/tools", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    tools = r.json()["tools"]
    assert any(t["name"] == "calculator" for t in tools)


def test_agent_run(auth_headers):
    r = httpx.post(
        f"{BASE}/api/v1/agent/run",
        headers=auth_headers, timeout=30,
        json={"input": "用计算器算 2+2"},
    )
    assert r.status_code == 200
    assert "output" in r.json()


# ── API Keys ─────────────────────────────────────────────

def test_api_keys(auth_headers):
    r = httpx.post(
        f"{BASE}/api/v1/api-keys",
        headers=auth_headers, timeout=5,
        json={"name": "E2E Key"},
    )
    assert r.status_code == 201
    assert r.json()["key"].startswith("hipos-")

    key_id = r.json()["id"]
    r = httpx.get(f"{BASE}/api/v1/api-keys", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    assert any(k["id"] == key_id for k in r.json())

    r = httpx.delete(f"{BASE}/api/v1/api-keys/{key_id}", headers=auth_headers, timeout=5)
    assert r.status_code == 204


# ── RAG ──────────────────────────────────────────────────

def test_rag_pipeline(auth_headers):
    r = httpx.post(f"{BASE}/api/v1/rag/index", headers=auth_headers, timeout=5, json={
        "filename": "test.txt",
        "text": "hipos AI is a full-stack AI scaffold. It uses FastAPI backend.",
    })
    assert r.status_code == 200
    assert r.json()["chunks"] >= 1

    r = httpx.post(f"{BASE}/api/v1/rag/search", headers=auth_headers, timeout=5, json={
        "query": "hipos backend",
    })
    assert r.status_code == 200
    results = r.json()["results"]
    assert len(results) >= 1
    assert "FastAPI" in results[0]["content"]


# ── 仪表盘 ───────────────────────────────────────────────

def test_dashboard_stats(auth_headers):
    r = httpx.get(f"{BASE}/api/v1/dashboard/stats", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    assert "tokens" in r.json()


# ── 反馈 ──────────────────────────────────────────────────

def test_feedback(auth_headers):
    r = httpx.post(f"{BASE}/api/v1/feedback", headers=auth_headers, timeout=5, json={
        "rating": "like", "comment": "Great!",
    })
    assert r.status_code == 201
    assert r.json()["rating"] == "like"


# ── Service Accounts ─────────────────────────────────────

def test_service_accounts(auth_headers):
    r = httpx.post(f"{BASE}/api/v1/service-accounts", headers=auth_headers, timeout=5, json={
        "name": "E2E Agent", "scopes": "chat:write",
    })
    assert r.status_code == 201
    sa = r.json()
    assert sa["key"].startswith("hipos-sa-")
    assert "请立即保存" in sa["message"]

    r = httpx.get(f"{BASE}/api/v1/service-accounts", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    assert any(i["name"] == "E2E Agent" for i in r.json())

    r = httpx.delete(f"{BASE}/api/v1/service-accounts/{sa['id']}", headers=auth_headers, timeout=5)
    assert r.status_code == 204


# ── 提示词 + 技能 + Webhook + Changelog ────────────────────

def test_prompts(auth_headers):
    r = httpx.get(f"{BASE}/api/v1/prompts", headers=auth_headers, timeout=5)
    assert r.status_code == 200
    assert len(r.json()["templates"]) >= 1


def test_skills():
    r = httpx.get(f"{BASE}/api/v1/skills", timeout=5)
    assert r.status_code == 200
    assert r.json()["total"] >= 2


def test_webhook_events():
    r = httpx.get(f"{BASE}/api/v1/webhooks/events", timeout=5)
    assert r.status_code == 200
    assert len(r.json()["events"]) >= 1


def test_changelog():
    r = httpx.get(f"{BASE}/api/v1/changelog", timeout=5)
    assert r.status_code == 200
    assert len(r.json()["versions"]) >= 4


# ── RBAC（DB 驱动裁决）─────────────────────────────────


def test_rbac_admin_menu_write(auth_headers):
    """DB 驱动 RBAC：admin 拥有 menu:write，可创建/删除菜单。"""
    r = httpx.post(f"{BASE}/api/v1/menus", headers=auth_headers, timeout=5,
                   json={
                       "code": "e2e_rbac_menu",
                       "name": "RBAC 验证",
                       "path": "/e2e_rbac",
                   })
    assert r.status_code == 201
    r = httpx.delete(
        f"{BASE}/api/v1/menus/e2e_rbac_menu",
        headers=auth_headers,
        timeout=5,
    )
    assert r.status_code == 200


def test_rbac_user_forbidden_menu_write():
    """DB 驱动 RBAC：user 角色无 menu:write，写菜单被 403 拒绝。"""
    login = httpx.post(f"{BASE}/api/v1/auth/login", timeout=5,
                       json={"username": "user", "password": "hipos"})
    assert login.status_code == 200
    # token 仅经 HttpOnly Cookie 下发
    headers = {"Authorization": f"Bearer {login.cookies['access_token']}"}
    r = httpx.post(f"{BASE}/api/v1/menus", headers=headers, timeout=5,
                   json={
                       "code": "e2e_rbac_forbidden",
                       "name": "不应成功",
                       "path": "/x",
                   })
    assert r.status_code == 403
