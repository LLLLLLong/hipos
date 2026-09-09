"""AgentConfigRepository.list_all keyword 过滤单测。

共享 hipos_test PostgreSQL 库（同 test_workflow_repository 惯例），直连 repo 不经 HTTP，覆盖：
- keyword 命中 name/code/model/description-only 各搜索路径
- keyword 无命中 → 空列表
- 空 keyword → 全量
- ilike 大小写不敏感（样本含大写，用小写 keyword 命中）
- 分页：page_size 截断但 total 为命中全量、翻页切片互补、keyword+分页组合、越界页空 items
样本含一条 description=None、一条 model=None，验证 NULL 列不干扰 ilike 过滤。
"""

import os

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.crud.agent_config_repository import AgentConfigRepository
from src.infra.database import Base
from src.models.agent_config import AgentConfig

# 四行样本：各字段命中词相互独立便于断言单一搜索路径；Beta 行 description=None，
# Alpha 行 model=None；code/name 含大写字母供大小写不敏感断言。
_AGENTS = [
    {"agent_id": "alpha_agent", "code": "AGT-A01", "name": "Alpha 数据分析师",
     "description": "专注数据可视化洞察", "model": None},
    {"agent_id": "beta_agent", "code": "AGT-B02", "name": "Beta 智能翻译官",
     "description": None, "model": "deepseek-reasoner"},
    {"agent_id": "gamma_agent", "code": "AGT-G03", "name": "伽马代码审查",
     "description": "交付前全面代码审查流程", "model": "deepseek-v4-flash"},
    {"agent_id": "delta_agent", "code": "AGT-D04", "name": "Delta 知识库助手",
     "description": "基于知识库的问答", "model": "deepseek-chat"},
]
_ALL = {a["agent_id"] for a in _AGENTS}


@pytest_asyncio.fixture(scope="module")
async def dbmaker(db_url):
    """一次性建表 + 灌入 4 行样本数据。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        repo = AgentConfigRepository(db)
        for a in _AGENTS:
            if any(v is None for v in a.values()):
                # ORM create 会把 None 触发列 default 兜底（存成默认值/空串），无法表达
                # 可空行；description=None/model=None 两行用 Core insert 直写真 NULL，
                # 贴近真实存量可空行，验证 ilike 对 NULL 列自然不命中。
                await db.execute(sa.insert(AgentConfig).values(**a))
            else:
                await repo.create(a)
        await db.commit()
    yield maker
    await engine.dispose()


async def _query(dbmaker, keyword: str = ""):
    """跑一次 list_all(keyword) 并返回命中 agent_id 集合。"""
    async with dbmaker() as db:
        items, _total = await AgentConfigRepository(db).list_all(keyword=keyword)
    return {a.agent_id for a in items}


async def _page(dbmaker, *, keyword: str = "", page: int = 1, page_size: int = 10):
    """跑一次 list_all 分页并返回 (当页 agent_id 列表, total)。"""
    async with dbmaker() as db:
        items, total = await AgentConfigRepository(db).list_all(
            keyword=keyword, page=page, page_size=page_size
        )
    return [a.agent_id for a in items], total


async def test_keyword_matches_name(dbmaker):
    # “翻译”仅存在于 beta.name → 命中 beta_agent
    assert await _query(dbmaker, keyword="翻译") == {"beta_agent"}


async def test_keyword_matches_code(dbmaker):
    assert await _query(dbmaker, keyword="G03") == {"gamma_agent"}


async def test_keyword_matches_model(dbmaker):
    # “reasoner”仅存在于 beta.model（其 description=None，验证 NULL 描述列不干扰）
    assert await _query(dbmaker, keyword="reasoner") == {"beta_agent"}


async def test_keyword_matches_description_only(dbmaker):
    # “问答”仅存在于 delta.description（name/code/model 均无此词）
    assert await _query(dbmaker, keyword="问答") == {"delta_agent"}


async def test_keyword_no_match_returns_empty(dbmaker):
    assert await _query(dbmaker, keyword="不存在的关键词") == set()


async def test_empty_keyword_lists_all(dbmaker):
    assert await _query(dbmaker) == _ALL


async def test_keyword_case_insensitive(dbmaker):
    # name 为 “Beta 智能翻译官”，用小写 keyword 命中（ilike 不区分大小写）
    assert await _query(dbmaker, keyword="beta") == {"beta_agent"}


async def test_keyword_case_insensitive_model(dbmaker):
    # model “deepseek-v4-flash” 全大写片段 FLASH 用小写命中（仅 gamma 有）
    assert await _query(dbmaker, keyword="flash") == {"gamma_agent"}


# ── 分页 ─────────────────────────────────────────────

async def test_page_size_truncates_but_total_is_full(dbmaker):
    # page_size=2 截断当页为 2 行，但 total 仍是空 keyword 命中全量 4
    items, total = await _page(dbmaker, page_size=2)
    assert len(items) == 2 and total == 4


async def test_empty_keyword_page2_returns_next_slice(dbmaker):
    # 空 keyword + page_size=2：两页切片互补且无交集，total 均为全量
    p1, total1 = await _page(dbmaker, page_size=2)
    p2, total2 = await _page(dbmaker, page=2, page_size=2)
    assert set(p1) | set(p2) == _ALL and set(p1) & set(p2) == set()
    assert len(p1) == len(p2) == 2 and total1 == total2 == 4


async def test_keyword_with_pagination(dbmaker):
    # “deepseek” 命中 beta/gamma/delta 三行（其 model 均含该词）；page_size=2 截成 2+1
    hit = {"beta_agent", "gamma_agent", "delta_agent"}
    p1, total1 = await _page(dbmaker, keyword="deepseek", page_size=2)
    p2, total2 = await _page(dbmaker, keyword="deepseek", page=2, page_size=2)
    assert set(p1) | set(p2) == hit and set(p1) & set(p2) == set()
    assert len(p1) == 2 and len(p2) == 1 and total1 == total2 == 3


async def test_page_out_of_range_returns_empty_items_but_total(dbmaker):
    # 越界页返回空 items，但 total 仍为命中全量 4
    items, total = await _page(dbmaker, page=999)
    assert items == [] and total == 4
