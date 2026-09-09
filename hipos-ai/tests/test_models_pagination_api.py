"""模型列表分页契约测试 —— GET /api/v1/models 可选 page/page_size。

合并源 = DB model_configs(种子 N 条) + LiteLLM 可用模型。为确定性隔离 LiteLLM：
monkeypatch check_available/list_models，让 total 恒等于 DB 种子行数。

共享 hipos_test PostgreSQL 库 + app.dependency_overrides[get_db]。
"""

import os
import uuid

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.api.v1 import models_api
from src.infra.database import Base, get_db
from src.main import app
from src.models.model_config import ModelConfig

_N = 5  # DB 种子模型数


def _no_litellm(monkeypatch):
    """隔离 LiteLLM 合并源：check_available False、list_models 空，total 确定性 = DB 行数。"""
    monkeypatch.setattr(models_api.LiteLLMAdapter, "check_available",
                        classmethod(lambda cls: False))
    monkeypatch.setattr(models_api.LiteLLMAdapter, "list_models",
                        classmethod(lambda cls: []))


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
    """种子 _N 条内置模型（priority 递增保证顺序稳定）。"""
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        for i in range(_N):
            db.add(ModelConfig(id=uuid.uuid4(), code=f"MDL-P{i}", model_id=f"page-model-{i}",
                               name=f"分页模型{i}", provider="test",
                               is_builtin=True, is_active=True, priority=i + 1))
        await db.commit()
    return _N


@pytest_asyncio.fixture(scope="module")
async def client(engine, seeded):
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


async def test_no_param_full_shape_unchanged(client, monkeypatch):
    """无参 → 全量返回：形状与未分页时一致（无分页键），含指标键。"""
    _no_litellm(monkeypatch)
    r = await client.get("/api/v1/models")
    assert r.status_code == 200
    body = r.json()
    assert len(body["models"]) == _N
    assert body["total"] == _N
    assert "default" in body and "litellm_available" in body
    assert "page" not in body and "page_size" not in body and "total_pages" not in body
    m = body["models"][0]
    for k in ("today_calls", "today_tokens", "today_cost", "avg_latency_ms"):
        assert k in m, f"指标键 {k} 缺失"


async def test_page_slicing_returns_partial(client, monkeypatch):
    """page=1&page_size=2 → 2 条 items + total 全量 + total_pages=ceil(5/2)=3。"""
    _no_litellm(monkeypatch)
    r = await client.get("/api/v1/models", params={"page": 1, "page_size": 2})
    assert r.status_code == 200
    body = r.json()
    assert len(body["models"]) == 2
    assert body["total"] == _N
    assert body["total_pages"] == 3
    assert body["page"] == 1 and body["page_size"] == 2


async def test_last_page_partial(client, monkeypatch):
    """末页不足 page_size：page=3&page_size=2 → 1 条(5-2*2)。"""
    _no_litellm(monkeypatch)
    r = await client.get("/api/v1/models", params={"page": 3, "page_size": 2})
    body = r.json()
    assert len(body["models"]) == 1
    assert body["total"] == _N and body["total_pages"] == 3


async def test_page_out_of_range_empty_items_but_total(client, monkeypatch):
    """page 越界 → items 空但 total 仍全量、total_pages 正确。"""
    _no_litellm(monkeypatch)
    r = await client.get("/api/v1/models", params={"page": 9, "page_size": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["models"] == []
    assert body["total"] == _N
    assert body["total_pages"] == 3


async def test_total_consistent_no_param_vs_paged(client, monkeypatch):
    """无参与分页请求 total 一致（分页作用于合并后数组，不丢行）。"""
    _no_litellm(monkeypatch)
    full = (await client.get("/api/v1/models")).json()
    paged = (await client.get("/api/v1/models", params={"page": 1, "page_size": 2})).json()
    assert full["total"] == paged["total"] == _N
    # 全量前 2 条 == 第一页 2 条（顺序稳定）
    assert [m["id"] for m in full["models"][:2]] == [m["id"] for m in paged["models"]]
