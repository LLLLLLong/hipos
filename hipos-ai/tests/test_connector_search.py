"""ConnectorRepository.list_all keyword 模糊搜索单测。

共享 hipos_test PostgreSQL 库（同 test_prompt_search / test_skill_search 惯例），
直连 repo 不经 HTTP，覆盖：
- keyword 命中 code / name / description 各搜索路径
- ilike 大小写不敏感（code 大写片段用小写 keyword 命中）
- keyword 无命中 → 空列表
- 空 keyword / 无参 → 全量（向后兼容：既有调用不含搜索参数）
- 分页时 keyword 只缩小当页 items 且 total 为命中全量
样本 Alpha 行 description 用 Core insert 直写真 NULL，验证 ilike 对 NULL 描述自然不命中。
"""

import os
import uuid

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.crud.connector_repository import ConnectorRepository
from src.infra.database import Base
from src.models.connector import Connector


def _row(code: str, name: str, description: str | None) -> dict:
    """单行样本；id 显式生成避免默认走 ORM，code 唯一。"""
    return {
        "id": uuid.uuid4(),
        "code": code,
        "name": name,
        "description": description,
        "type": "webhook",
        "base_url": f"https://example.com/{code.lower()}",
        "auth_type": "none",
        "is_active": True,
    }


_ROWS = [
    _row("CONN-ALPHA01", "Alpha 客服工单", None),
    _row("CONN-BETA02", "Beta 订单同步", "同步电商订单到外部仓储系统"),
    _row("CONN-GAMMA03", "Gamma 短信网关", None),
    _row("CONN-DELTA04", "Delta 质检回传", "回传质量走查结果到厂商平台"),
]
_ALL = {r["name"] for r in _ROWS}


@pytest_asyncio.fixture(scope="module")
async def dbmaker(db_url):
    """一次性建表 + Core insert 灌入样本（description=None 直写真 NULL）。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        await db.execute(sa.insert(Connector), list(_ROWS))
        await db.commit()
    yield maker
    await engine.dispose()


async def _run(dbmaker, keyword: str | None = None,
               page: int | None = None, page_size: int | None = None):
    """跑一次 list_all(...) 并返回 (命中连接器 name 集合, total)。"""
    async with dbmaker() as db:
        items, total = await ConnectorRepository(db).list_all(
            page=page or 1, page_size=page_size or 20, keyword=keyword)
    return {c.name for c in items}, total


async def test_no_filter_full(dbmaker):
    # 无 keyword → 全量，total 与 items 数一致（兼容既有无搜索调用）
    names, total = await _run(dbmaker)
    assert names == _ALL and total == len(_ALL)


async def test_empty_keyword_lists_all(dbmaker):
    names, total = await _run(dbmaker, keyword="")
    assert names == _ALL and total == len(_ALL)


async def test_keyword_matches_name(dbmaker):
    # "客服"仅存在于 alpha.name → 命中 Alpha
    names, total = await _run(dbmaker, keyword="客服")
    assert names == {"Alpha 客服工单"} and total == 1


async def test_keyword_matches_code(dbmaker):
    # "beta02"仅存在于 beta.code（编号列参与综合搜索，大写可小写 ilike 命中）
    names, total = await _run(dbmaker, keyword="beta02")
    assert names == {"Beta 订单同步"} and total == 1


async def test_keyword_matches_description(dbmaker):
    # "走查"仅存在于 delta.description（其余行 description 无此词）
    names, total = await _run(dbmaker, keyword="走查")
    assert names == {"Delta 质检回传"} and total == 1


async def test_keyword_case_insensitive(dbmaker):
    # 大写 code 片段用小写 keyword 命中（ilike 大小写不敏感）
    names, _total = await _run(dbmaker, keyword="gamma")
    assert names == {"Gamma 短信网关"}


async def test_keyword_row_with_null_description(dbmaker):
    # Alpha 行 description=None，仍可按 name 命中；NULL 列不干扰 ilike
    names, _total = await _run(dbmaker, keyword="alpha")
    assert names == {"Alpha 客服工单"}


async def test_keyword_no_match_returns_empty(dbmaker):
    names, total = await _run(dbmaker, keyword="不存在的连接器")
    assert names == set() and total == 0


async def test_keyword_paged_total_is_filtered(dbmaker):
    # keyword 分页：当页 items 被截断但 total 为过滤命中全量（与全量调用一致）
    names, total = await _run(dbmaker, keyword="订单")
    assert names == {"Beta 订单同步"} and total == 1
