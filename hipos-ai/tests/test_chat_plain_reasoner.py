"""plain chat_stream + reasoner 契约测试 —— 思考不丢、SSE 标签契约不变。

后补覆盖（reasoner 思考对 plain 非 agent 消息的持久化与实时下发）：
- POST /api/v1/chat（SSE 流）mock gateway 吐 reasoning+content 增量 →
    ① SSE 正文首 chunk 前仍内联 <think>/</think>（前端 parser 依赖的契约，字节不变）；
    ② 持久化 assistant 消息 think_content=原始推理文本、content 无标签污染；
- 非流式 POST /api/v1/chat/generate 带 conversation_id 时同样落 think_content。

通过 app.dependency_overrides 将 get_db 指向共享 hipos_test PG 库；monkeypatch 隔离
setup_request / EnhancedGateway / 审计，聚焦 event_stream 的累积与持久化逻辑。
"""

import os
import uuid
from types import SimpleNamespace

# conftest 已注入；此处再防御一次，保证本文件单独运行时 JWT 可用
os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.security import create_token, hash_password
from src.infra.database import Base, get_db
from src.main import app
from src.models.conversation import Conversation, Message
from src.models.user import User

_REASONING = "先分析输入，再逐步推导\n这是第二条推理增量"
_BODY = "以上是思考过程，这里是正式回答。"


class _FakeGateway:
    """伪 EnhancedGateway：stream 按预设增量吐 reasoning / content / done。"""

    def __init__(self, **kwargs):
        pass

    async def stream(self, **kwargs):
        # 首 chunk reasoning（事件流会补 <think> 开标签）
        yield {"type": "reasoning", "delta": "先分析输入，再逐步推导\n"}
        yield {"type": "reasoning", "delta": "这是第二条推理增量"}
        yield {"type": "content", "delta": _BODY}
        yield {"type": "done", "content": _BODY, "usage": None}

    async def generate(self, **kwargs):
        """非流式：返回统一 {role, content, usage} + reasoning_content。"""
        return {
            "role": "assistant",
            "content": _BODY,
            "reasoning_content": _REASONING,
            "usage": None,
        }


def _auth(user_id: str) -> dict:
    return {"Authorization": f"Bearer {create_token(user_id, ['user'])}"}


async def _install_fakes(monkeypatch, msgs):
    """把 chat 模块重依赖替换为测试替身，仅保留流式累积 + persist 真实路径。"""
    from src.api.v1 import chat_api

    async def _fake_setup_request(request, db, model_override=None, user=None):
        return (msgs, "hi", "deepseek-v4-pro", {"reason": "user_specified"})

    async def _fake_log_route_decision(db, client_ip, user, routing_info):
        return None

    monkeypatch.setattr(chat_api, "setup_request", _fake_setup_request)
    monkeypatch.setattr(chat_api, "log_route_decision", _fake_log_route_decision)
    monkeypatch.setattr(chat_api, "EnhancedGateway", _FakeGateway)
    # 语义缓存命中会跳过模型调用，本测试要直通模型路径 → 恒不命中
    monkeypatch.setattr(
        chat_api,
        "cache",
        SimpleNamespace(
            get=lambda *a, **k: None,
            set=lambda *a, **k: None,
            stats=lambda: {},
        ),
    )


@pytest_asyncio.fixture(scope="module")
async def _engine(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="module")
async def seeded(_engine):
    """用户 + 一条空对话（新对话首轮，标题自动生成走 persist）。"""
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    user_id = uuid.uuid4()
    conv_id = uuid.uuid4()
    async with maker() as db:
        db.add(
            User(
                username="r1tester",
                email="r1@hipos.ai",
                hashed_password=hash_password("Hipos123!"),
                code="USR-R1",
                id=user_id,
            )
        )
        db.add(Conversation(id=conv_id, user_id=user_id, title="新对话"))
        await db.commit()
    return {"user_id": str(user_id), "conv_id": str(conv_id)}


@pytest_asyncio.fixture(scope="module")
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


# ── 流式：SSE 内联标签契约 + think_content 落库 ───────────────


async def test_plain_stream_reasoner_sse_tags_and_persist(_engine, seeded, monkeypatch, client):
    """reasoning 增量经 event_stream 时：SSE 首 chunk 前补 <think>、正文前补 </think>；
    持久化消息 think_content=原始推理、content 无标签污染。"""
    msgs = [{"role": "user", "content": "hi"}]
    await _install_fakes(monkeypatch, msgs)
    resp = await client.post(
        "/api/v1/chat",
        headers=_auth(seeded["user_id"]),
        json={
            "conversation_id": seeded["conv_id"],
            "messages": [{"role": "user", "content": "hi"}],
            "model": "deepseek-v4-pro",
        },
    )
    assert resp.status_code == 200
    # SSE 响应须禁压缩（Cache-Control: no-transform，RFC 7234 §5.2.2.4）：Umi/express 类
    # dev 代理默认 gzip text/event-stream，gzip 攒完整响应才 flush → SSE 整段缓冲到尾，
    # 前端「思考+正文到齐才一次性渲染」。no-transform 令压缩中间件放行，保持逐 chunk 透传。
    assert resp.headers.get("cache-control") == "no-transform"
    assert resp.headers.get("content-type", "").startswith("text/event-stream")
    text = resp.text
    # SSE 下发形状不变：<think> 开标签 + </think> 闭合 + 正文（前端 parser 契约）
    assert "<think>先分析输入，再逐步推导" in text
    assert "</think>" in text
    assert _BODY in text
    assert "[DONE]" in text

    # 持久化：assistant 消息 think_content 为原始推理（无标签）、content 无标签污染
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.id == uuid.UUID(seeded["conv_id"]), Message.role == "assistant")
        )
        rows = (await db.execute(stmt)).scalars().all()
    assert len(rows) == 1
    ai = rows[0]
    assert ai.think_content == _REASONING
    assert ai.content == _BODY
    assert "<think>" not in ai.content
    assert "</think>" not in ai.content
    # 思考耗时：reasoning→content 打点落库（fake gateway 即时 → ≈0.0，非 None）
    assert ai.think_seconds is not None
    assert ai.think_seconds >= 0


async def test_plain_stream_no_reasoning_persists_empty_think(_engine, seeded, monkeypatch, client):
    """普通模型（无 reasoning 增量）：think_content 落空（None），行为零变化。"""
    from src.api.v1 import chat_api

    msgs = [{"role": "user", "content": "hi"}]
    await _install_fakes(monkeypatch, msgs)
    monkeypatch.setattr(
        chat_api,
        "EnhancedGateway",
        type(
            "_Plain",
            (),
            {"__init__": lambda self, **kw: None, "stream": lambda self, **kw: _plain_chunks()},
        ),
    )
    # 新开一条会话，避免与上一测试的 assistant 消息串行
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    conv_id = uuid.uuid4()
    async with maker() as db:
        db.add(Conversation(id=conv_id, user_id=uuid.UUID(seeded["user_id"]), title="新对话"))
        await db.commit()

    resp = await client.post(
        "/api/v1/chat",
        headers=_auth(seeded["user_id"]),
        json={
            "conversation_id": str(conv_id),
            "messages": [{"role": "user", "content": "hi"}],
            # 测试假 id（不绑真实模型）：表达「无思考普通模型」，V4 两档均为思考档
            "model": "test-model",
        },
    )
    assert resp.status_code == 200
    assert "<think>" not in resp.text

    async with maker() as db:
        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.id == conv_id, Message.role == "assistant")
        )
        ai = (await db.execute(stmt)).scalars().first()
    assert ai is not None
    assert ai.content == _BODY
    assert ai.think_content in (None, "")
    # 无 reasoning → 无思考窗口，think_seconds 恒 NULL（不编造）
    assert ai.think_seconds is None


async def _plain_chunks():
    yield {"type": "content", "delta": _BODY}
    yield {"type": "done", "content": _BODY, "usage": None}


# ── 非流式 generate：带 conversation 持久化时同样落 think_content ──


async def test_plain_generate_persists_reasoning(_engine, seeded, monkeypatch, client):
    """POST /chat/generate（非流式）reasoner：ChatResponse 带 reasoning_content，
    且带 conversation_id 时持久化 think_content（与流式语义一致）。"""
    msgs = [{"role": "user", "content": "hi"}]
    await _install_fakes(monkeypatch, msgs)
    # 新会话：generate 端点依赖 require_scope 同 get_current_user，直通 fake gateway
    maker = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)
    conv_id = uuid.uuid4()
    async with maker() as db:
        db.add(Conversation(id=conv_id, user_id=uuid.UUID(seeded["user_id"]), title="新对话"))
        await db.commit()

    resp = await client.post(
        "/api/v1/chat/generate",
        headers=_auth(seeded["user_id"]),
        json={
            "conversation_id": str(conv_id),
            "messages": [{"role": "user", "content": "hi"}],
            "model": "deepseek-v4-pro",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["reasoning_content"] == _REASONING
    assert body["content"] == _BODY

    async with maker() as db:
        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Conversation.id == conv_id, Message.role == "assistant")
        )
        ai = (await db.execute(stmt)).scalars().first()
    assert ai is not None
    assert ai.think_content == _REASONING
    assert ai.content == _BODY
