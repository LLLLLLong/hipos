"""PromptRepository.list_all 过滤/分页单测。

共享 hipos_test PostgreSQL 库（同 test_skill_search 惯例），直连 repo 不经 HTTP，覆盖：
- type 过滤（system/fewshot/tool）
- keyword 命中 name / description / code 各搜索路径
- keyword 无命中 → 空列表
- 空 keyword / 无参 → 全量
- ilike 大小写不敏感（样本 name 含大写字母，用小写 keyword 命中）
- type+keyword 组合过滤
- page_size 截断但当页 total 为命中全量
- page 越界空 items 但 total 正确
样本 Alpha/Gamma 行 description=None（用 Core insert 直写真 NULL，规避 ORM default=""
兜底），验证 ilike 对 NULL 描述列自然不命中、不干扰 name/type 等路径命中。
"""

import os

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.crud.prompt_repository import PromptRepository
from src.infra.database import Base
from src.models.prompt_template import PromptTemplate

# 四行样本：type/搜索词相互独立便于断言单一搜索路径；Alpha/Gamma 行 description=None，
# name 含大写字母供大小写不敏感断言；system_prompt 给占位值即可。
_PROMPTS = [
    {"code": "PRM-ALPHA01", "name": "Alpha 客服话术模板", "description": None,
     "type": "system", "version": "1.0", "is_active": True, "few_shots": [],
     "variables": [], "system_prompt": "针对客服场景生成回复。"},
    {"code": "PRM-BETA02", "name": "Beta 智能翻译模板",
     "description": "擅长跨语言翻译场景", "type": "fewshot", "version": "1.0",
     "is_active": True, "few_shots": [], "variables": [],
     "system_prompt": "中英互译指令。"},
    {"code": "PRM-GAMMA03", "name": "Gamma 日志审查模板", "description": None,
     "type": "tool", "version": "1.0", "is_active": True, "few_shots": [],
     "variables": [], "system_prompt": "日志聚合与异常定位指令。"},
    {"code": "PRM-DELTA04", "name": "Delta 质检评估模板",
     "description": "交付前质量走查场景", "type": "fewshot", "version": "1.0",
     "is_active": True, "few_shots": [], "variables": [],
     "system_prompt": "评估交付质量。"},
]
_ALL = {p["name"] for p in _PROMPTS}


@pytest_asyncio.fixture(scope="module")
async def dbmaker(db_url):
    """一次性建表 + Core insert 灌入 4 行样本数据（description=None 直写真 NULL）。"""
    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as db:
        # ORM add(None) 会被 description 列 default="" 兜底、无法表达存量空语义，
        # 全部走 Core insert 直写真 NULL/指定值，贴近真实存量数据。
        await db.execute(sa.insert(PromptTemplate), list(_PROMPTS))
        await db.commit()
    yield maker
    await engine.dispose()


async def _run(dbmaker, keyword: str = "", prompt_type: str | None = None,
               page: int | None = None, page_size: int | None = None):
    """跑一次 list_all(...) 并返回 (命中模板 name 集合, total)。"""
    async with dbmaker() as db:
        items, total = await PromptRepository(db).list_all(
            keyword=keyword, prompt_type=prompt_type, page=page, page_size=page_size)
    return {t.name for t in items}, total


async def _query(dbmaker, keyword: str = "", prompt_type: str | None = None):
    """跑一次 list_all(...) 并返回命中模板 name 集合。"""
    names, _total = await _run(dbmaker, keyword=keyword, prompt_type=prompt_type)
    return names


async def test_type_filter(dbmaker):
    assert await _query(dbmaker, prompt_type="system") == {"Alpha 客服话术模板"}
    assert await _query(dbmaker, prompt_type="tool") == {"Gamma 日志审查模板"}
    assert await _query(dbmaker, prompt_type="fewshot") == {
        "Beta 智能翻译模板", "Delta 质检评估模板"}


async def test_type_filter_total(dbmaker):
    names, total = await _run(dbmaker, prompt_type="fewshot")
    assert len(names) == 2 and total == 2


async def test_keyword_matches_name(dbmaker):
    # "话术"仅存在于 alpha.name → 命中 Alpha（name 含大写 A，中文词不受大小写影响）
    assert await _query(dbmaker, keyword="话术") == {"Alpha 客服话术模板"}


async def test_keyword_case_insensitive(dbmaker):
    # 大写 name 片段用小写 keyword 命中（ilike 大小写不敏感）
    assert await _query(dbmaker, keyword="alpha") == {"Alpha 客服话术模板"}


async def test_keyword_matches_description_only(dbmaker):
    # "走查"仅存在于 delta.description（name/description 其余行均无此词）
    assert await _query(dbmaker, keyword="走查") == {"Delta 质检评估模板"}


async def test_keyword_matches_code(dbmaker):
    # "delta04"仅存在于 delta.code（编号列参与综合搜索；大写片段可小写 ilike 命中）
    assert await _query(dbmaker, keyword="delta04") == {"Delta 质检评估模板"}


async def test_keyword_row_with_null_description(dbmaker):
    # Alpha 行 description=None，仍可按 name 命中，NULL 列不干扰 ilike
    assert await _query(dbmaker, keyword="gamma") == {"Gamma 日志审查模板"}


async def test_keyword_no_match_returns_empty(dbmaker):
    names, total = await _run(dbmaker, keyword="不存在的关键词")
    assert names == set() and total == 0


async def test_empty_keyword_lists_all(dbmaker):
    assert await _query(dbmaker) == _ALL


async def test_no_filter_full(dbmaker):
    # 无参调用 → 全量返回，total 与 items 数一致
    names, total = await _run(dbmaker)
    assert names == _ALL and total == len(_ALL)


async def test_page_size_truncates_but_total_full(dbmaker):
    # page_size=2 当页仅 2 行，但 total 仍为过滤命中全量 4；两页合拢 == 全量
    names1, total1 = await _run(dbmaker, page=1, page_size=2)
    assert len(names1) == 2 and total1 == 4
    names2, total2 = await _run(dbmaker, page=2, page_size=2)
    assert len(names2) == 2 and total2 == 4
    assert names1 | names2 == _ALL


async def test_keyword_plus_type(dbmaker):
    # "翻译"仅命中 beta（fewshot）→ 叠加 type=system 空 / fewshot 命中，total 同步
    names_sys, total_sys = await _run(dbmaker, keyword="翻译", prompt_type="system")
    assert names_sys == set() and total_sys == 0
    names_fs, total_fs = await _run(dbmaker, keyword="翻译", prompt_type="fewshot")
    assert names_fs == {"Beta 智能翻译模板"} and total_fs == 1


async def test_type_plus_keyword_total_only_that_type(dbmaker):
    # "质检"仅命中 delta（fewshot）；tool 类型叠加后无命中，但 fewshot 命中数=1
    names, total = await _run(dbmaker, keyword="质检", prompt_type="fewshot")
    assert names == {"Delta 质检评估模板"} and total == 1


async def test_page_out_of_range_empty_but_total(dbmaker):
    # page=99 越界 → 当页空，但 total 仍为过滤命中全量 4
    names, total = await _run(dbmaker, page=99, page_size=10)
    assert names == set()
    assert total == 4


async def test_paged_total_matches_unpaged(dbmaker):
    # 分页请求的 total 与无参全量 total 一致（过滤条件同 → 命中总数不受分页影响）
    _names, full_total = await _run(dbmaker)
    names_p, paged_total = await _run(dbmaker, page=1, page_size=3)
    assert len(names_p) == 3 and paged_total == full_total == 4
