"""HiposClient 测试共用替身：最小 httpx.Client 仿制，记录调用并返回固定响应，零网络可测。"""

import pytest


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def json(self) -> dict:
        return self._payload


# 流式响应示例：content 事件 + 非 content 事件（工具轨迹）+ [DONE]，验证只透出 content
SSE_LINES = [
    'data: {"type": "content", "delta": "你好"}',
    'data: {"type": "tool_call", "seq": 1, "tool": "calculator"}',
    'data: {"type": "content", "delta": "，1+1=2"}',
    'data: [DONE]',
]


class _FakeStream:
    """httpx.stream 上下文管理器仿制：iter_lines 返回预置 SSE 行并记录调用。"""

    def __init__(self, owner, url: str, headers: dict) -> None:
        self._owner = owner
        self._url = url
        self._headers = headers

    def __enter__(self) -> "_FakeStream":
        return self

    def __exit__(self, *exc) -> bool:
        return False

    def iter_lines(self):
        self._owner.calls.append(("stream", self._url, self._headers))
        return iter(SSE_LINES)


class _FakeHttpx:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def post(self, url: str, json: dict | None = None, headers: dict | None = None):
        self.calls.append(("post", url, json, headers))
        return _FakeResp({"token": "fake-jwt"})

    def get(self, url: str, headers: dict | None = None):
        self.calls.append(("get", url, headers))
        return _FakeResp({"items": []})

    def delete(self, url: str, headers: dict | None = None):
        self.calls.append(("delete", url, headers))
        return _FakeResp({})

    def stream(self, method: str, url: str, json: dict | None = None, headers: dict | None = None):
        return _FakeStream(self, url, headers)


@pytest.fixture
def fake_httpx(monkeypatch):
    """替换 hipos.httpx.Client，让 HiposClient 全程走替身、零网络。"""
    fake = _FakeHttpx()
    monkeypatch.setattr("hipos.httpx.Client", lambda *a, **k: fake)
    return fake
