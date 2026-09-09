"""WorkflowRepository.list_all 关键词过滤 + 分页单测。

共享 hipos_test PostgreSQL 库（同 test_usage_principal_unit 惯例），直连 repo 不经 HTTP，覆盖：
- keyword 命中 name/code/description 任一 → items 命中且 total 为命中数（count 也带
  过滤，不回落全表总数——回归「total 恒为全库数」这一正确性点）
- keyword 无命中 → 空列表 + total 0
- 空 keyword 全量；keyword 与分页组合（page_size 截断但 total 仍为命中数）
"""

import os

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.crud.workflow_repository import WorkflowRepository
from src.infra.database import Base

# name/code/description 三行，命中词相互独立便于断言各字段搜索路径
_WORKFLOWS = [
    {"name": "客户工单流程", "code": "WF-A1", "description": "处理客服工单"},
    {"name": "订单审批", "code": "WF-B2", "description": "审批流程演示"},
    {"name": "数据清洗", "code": "WF-C3", "description": None},
]


@pytest_asyncio.fixture(scope="module")
async def dbmaker(db_url):
    """一次性建表 + 灌入 3 行样本数据。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        repo = WorkflowRepository(db)
        for w in _WORKFLOWS:
            await repo.create(w)
        await db.commit()
    yield maker
    await engine.dispose()


async def _query(dbmaker, keyword: str = "", page: int = 1, page_size: int = 20):
    """跑一次 list_all 并返回 {命中 name 集合, total}。"""
    async with dbmaker() as db:
        items, total = await WorkflowRepository(db).list_all(
            keyword=keyword, page=page, page_size=page_size
        )
    return {w.name for w in items}, total


async def test_keyword_matches_name(dbmaker):
    names, total = await _query(dbmaker, keyword="客户")
    assert names == {"客户工单流程"} and total == 1


async def test_keyword_matches_code(dbmaker):
    names, total = await _query(dbmaker, keyword="WF-C3")
    assert names == {"数据清洗"} and total == 1


async def test_keyword_matches_description_only(dbmaker):
    # “演示”仅存在于 w2.description，命中也仅 w2（验证 count 已带过滤而非全表 3）
    names, total = await _query(dbmaker, keyword="演示")
    assert names == {"订单审批"} and total == 1


async def test_keyword_no_match_returns_empty(dbmaker):
    names, total = await _query(dbmaker, keyword="不存在的关键词")
    assert names == set() and total == 0


async def test_empty_keyword_lists_all(dbmaker):
    names, total = await _query(dbmaker)
    assert total == 3 and names == {"客户工单流程", "订单审批", "数据清洗"}


async def test_keyword_with_pagination_counts_full_hits(dbmaker):
    # 三行 code 均含 WF- → 命中 3；page_size=2 截断返回 2 条但 total 仍为 3
    names, total = await _query(dbmaker, keyword="WF-", page_size=2)
    assert len(names) == 2 and total == 3
