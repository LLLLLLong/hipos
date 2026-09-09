"""HiposClient 认证与各 API 冒烟测试 —— 纯 mock，无真实后端。"""

from hipos import HiposClient


def test_api_key_builds_bearer_header(fake_httpx):
    client = HiposClient(api_key="hipos-abc")
    client.chat.generate("你好")

    method, url, payload, headers = fake_httpx.calls[0]
    assert method == "post"
    assert url == "http://localhost:8500/api/v1/chat/generate"
    assert headers == {"Authorization": "Bearer hipos-abc"}
    assert payload["messages"] == [{"role": "user", "content": "你好"}]


def test_email_password_logs_in_then_reuses_token(fake_httpx):
    client = HiposClient(email="admin", password="hipos")
    client.conversations.list()

    login_method, login_url, _, login_headers = fake_httpx.calls[0]
    assert login_method == "post"
    assert login_url.endswith("/api/v1/auth/login")
    assert login_headers == {}  # 登录请求不带头

    list_method, list_url, list_headers = fake_httpx.calls[1]
    assert list_method == "get"
    assert list_url.endswith("/api/v1/conversations")
    assert list_headers == {"Authorization": "Bearer fake-jwt"}  # 复用登录换取的 token


def test_agent_run_posts_input(fake_httpx):
    client = HiposClient(api_key="k")
    client.agent.run("计算 128*37")

    _, url, payload, _ = fake_httpx.calls[0]
    assert url.endswith("/api/v1/agent/run")
    assert payload == {"input": "计算 128*37"}


def test_conversations_create_and_delete(fake_httpx):
    client = HiposClient(api_key="k")
    client.conversations.create("技术讨论")
    client.conversations.delete("conv-1")

    create_method, create_url, create_payload, _ = fake_httpx.calls[0]
    assert create_method == "post"
    assert create_url.endswith("/api/v1/conversations")
    assert create_payload == {"title": "技术讨论"}

    delete_method, delete_url, _ = fake_httpx.calls[1]
    assert delete_method == "delete"
    assert delete_url.endswith("/api/v1/conversations/conv-1")


def test_default_base_url_is_localhost(fake_httpx):
    client = HiposClient(api_key="k")
    client.chat.generate("hi")

    _, url, _, _ = fake_httpx.calls[0]
    assert url.startswith("http://localhost:8500/")
