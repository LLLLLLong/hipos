"""embedding 计费单测 —— OpenAI 兼容 embedder 每批 usage 落 token_usage。

用 httpx.MockTransport 注入 fake /embeddings 响应（含 OpenAI 兼容 usage），
断言 token_usage 行（endpoint=/embed、cost=0、total_tokens 正确、分批各一条），
并确认结果正确性（向量/维度）不被破坏；LocalEmbedder 不记账。
共享 hipos_test PG 库（drop_all+create_all 隔离）。
"""

import json
import uuid

import httpx
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.infra.database import Base
from src.models.token_usage import TokenUsage
from src.rag.embedder import LocalEmbedder, OpenAIEmbedder
from tests._db import add_user


@pytest_asyncio.fixture
async def _db(db_url):
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        yield db
    await engine.dispose()


def _client_with(payload_fn):
    """构造返回 JSON 的 fake httpx 客户端（handler 依据请求 input 生成 data）。"""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(200, json=payload_fn(body))

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _usage_payload(body: dict, tokens: int = 7) -> dict:
    """OpenAI 兼容 /embeddings 响应：每输入一条一个 embedding + usage。"""
    items = body["input"]
    return {
        "data": [{"embedding": [0.1, 0.2, 0.3]} for _ in items],
        "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
    }


async def _usage_rows(_db: AsyncSession) -> list[TokenUsage]:
    return (await _db.execute(select(TokenUsage))).scalars().all()


async def test_openai_embed_records_usage_per_batch(_db):
    """每批 API 返回后各记一条 token_usage（endpoint=/embed、cost=0、归属用户）。"""
    embedder = OpenAIEmbedder(
        api_key="test-key", base_url="https://api.openai.com/v1", model="text-embedding-3-small"
    )
    embedder._http = _client_with(lambda body: _usage_payload(body, tokens=7))
    uid = await add_user(_db)  # token_usage.user_id FK → users 父行
    texts = [f"文本{i}" for i in range(45)]  # 3 批（batch_size=20）

    vectors = await embedder.embed(texts, db=_db, user_id=uid)
    assert len(vectors) == 45
    assert all(len(v) == 3 for v in vectors)
    assert embedder.dimension == 3  # 维度自动检测不受记账影响

    rows = await _usage_rows(_db)
    assert len(rows) == 3  # 每批一条
    assert all(r.model == "text-embedding-3-small" for r in rows)
    assert all(r.endpoint == "/embed" for r in rows)
    assert all(r.user_id == uid for r in rows)
    assert all(r.total_tokens == 7 for r in rows)
    assert all(r.prompt_tokens == 7 and r.completion_tokens == 0 for r in rows)
    assert all(r.cost_estimate == 0.0 for r in rows)  # embedding 无价不按 deepseek 回退
    await embedder.close()


async def test_openai_embed_no_db_skips_logging(_db):
    """无 db → 记账跳过、不崩溃（embedder 可独立测试）。"""
    embedder = OpenAIEmbedder(
        api_key="test-key", base_url="https://api.openai.com/v1", model="text-embedding-3-small"
    )
    embedder._http = _client_with(lambda body: _usage_payload(body))
    vectors = await embedder.embed(["你好"])
    assert vectors and len(vectors) == 1
    assert await _usage_rows(_db) == []
    await embedder.close()


async def test_openai_embed_usage_missing_falls_back_to_chars(_db):
    """响应无 usage → 按输入字符约 4 字符 1 token 兜底估算。"""
    embedder = OpenAIEmbedder(
        api_key="test-key", base_url="https://api.openai.com/v1", model="text-embedding-3-small"
    )
    # 构造无 usage 的响应
    embedder._http = _client_with(
        lambda body: {"data": [{"embedding": [0.1, 0.2, 0.3]} for _ in body["input"]]}
    )
    await embedder.embed(["你好世界，这是一个比较长的输入文本片段！"], db=_db)
    rows = await _usage_rows(_db)
    assert len(rows) == 1
    assert rows[0].total_tokens == max(1, len("你好世界，这是一个比较长的输入文本片段！") // 4)
    assert rows[0].endpoint == "/embed"
    await embedder.close()


async def test_local_embedder_never_bills(_db):
    """HashEmbedder 本地路径不记账（db 传入也忽略）。"""
    uid = uuid.uuid4()
    vectors = await LocalEmbedder().embed(["你好", "世界"], db=_db, user_id=uid)
    assert len(vectors) == 2
    total = (await _db.execute(
        select(func.count(TokenUsage.id))
    )).scalar() or 0
    assert total == 0
