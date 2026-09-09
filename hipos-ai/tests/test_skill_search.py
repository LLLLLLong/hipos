"""SkillRepository.list_all keyword 过滤单测。

共享 hipos_test PostgreSQL 库（同 test_workflow_repository 惯例），直连 repo 不经 HTTP，覆盖：
- keyword 命中 name/code/description/type/author 各搜索路径
- keyword 无命中 → 空列表
- 空 keyword → 全量
- ilike 大小写不敏感（样本含大写字母，用小写 keyword 命中）
样本 Alpha/Gamma 行 description=None（用 Core insert 直写真 NULL，规避 ORM default=""
兜底），验证 ilike 对 NULL 描述列自然不命中、不干扰 type 等路径命中。
"""

import os

os.environ.setdefault("JWT_SECRET_KEY", "pytest-secret-key-hipos-tests-0123456789abcdef")

import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.crud.skill_repository import SkillRepository
from src.infra.database import Base
from src.models.skill import Skill

# 四行样本：各字段命中词相互独立便于断言单一搜索路径；Alpha/Gamma 行 description=None，
# code/name 含大写字母供大小写不敏感断言；system_prompt 等不参与搜索的列给占位值即可。
# delta 行 is_installed=False（唯一未启动行），供 installed 启停过滤分页用例。
_SKILLS = [
    {"skill_id": "sk-alpha01", "code": "SKL-ALPHA01", "name": "Alpha 数据分析师",
     "description": None, "type": "system", "author": "官方",
     "system_prompt": "数据洞察与可视化建议。", "version": "1.0",
     "is_active": True, "is_installed": True, "variables": [], "few_shots": [],
     "tags": [], "when_to_use": ""},
    {"skill_id": "sk-beta02", "code": "SKL-BETA02", "name": "Beta 智能翻译官",
     "description": "擅长跨语言转换场景", "type": "fewshot", "author": "官方",
     "system_prompt": "中英互译。", "version": "1.0",
     "is_active": True, "is_installed": True, "variables": [], "few_shots": [],
     "tags": [], "when_to_use": ""},
    {"skill_id": "sk-gamma03", "code": "SKL-GAMMA03", "name": "伽马日志审查",
     "description": None, "type": "tool", "author": "官方",
     "system_prompt": "日志聚合与异常定位。", "version": "1.0",
     "is_active": True, "is_installed": True, "variables": [], "few_shots": [],
     "tags": [], "when_to_use": ""},
    {"skill_id": "sk-delta04", "code": "SKL-DELTA04", "name": "Delta 流程编排",
     "description": "交付前代码走查用", "type": "fewshot", "author": "社区创作小组",
     "system_prompt": "编排发布检查步骤。", "version": "1.0",
     "is_active": True, "is_installed": False, "variables": [], "few_shots": [],
     "tags": [], "when_to_use": ""},
]
_ALL = {s["name"] for s in _SKILLS}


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
        await db.execute(sa.insert(Skill), list(_SKILLS))
        await db.commit()
    yield maker
    await engine.dispose()


async def _run(dbmaker, keyword: str = "", installed: bool | None = None,
               page: int | None = None, page_size: int | None = None):
    """跑一次 list_all(...) 并返回 (命中技能 name 集合, total)。"""
    async with dbmaker() as db:
        items, total = await SkillRepository(db).list_all(
            keyword=keyword, installed=installed, page=page, page_size=page_size)
    return {s.name for s in items}, total


async def _query(dbmaker, keyword: str = ""):
    """跑一次 list_all(keyword) 并返回命中技能 name 集合。"""
    names, _total = await _run(dbmaker, keyword=keyword)
    return names


async def test_keyword_matches_name(dbmaker):
    # "翻译"仅存在于 beta.name → 命中 Beta（name 含大写 B，中文词不受大小写影响）
    assert await _query(dbmaker, keyword="翻译") == {"Beta 智能翻译官"}


async def test_keyword_matches_code(dbmaker):
    # 全大写 code 片段用小写 keyword 命中（ilike 大小写不敏感）
    assert await _query(dbmaker, keyword="gamma03") == {"伽马日志审查"}


async def test_keyword_matches_type(dbmaker):
    # "tool" 仅一行 type=tool（其 description=None，验证 NULL 描述列不干扰命中）
    assert await _query(dbmaker, keyword="tool") == {"伽马日志审查"}


async def test_keyword_matches_description_only(dbmaker):
    # "走查"仅存在于 delta.description（name/code/type/author 均无此词）
    assert await _query(dbmaker, keyword="走查") == {"Delta 流程编排"}


async def test_keyword_matches_author(dbmaker):
    # "小组"仅存在于 delta.author
    assert await _query(dbmaker, keyword="小组") == {"Delta 流程编排"}


async def test_keyword_matches_row_with_null_description(dbmaker):
    # Alpha 行 description=None，仍可按 name 命中，NULL 列不干扰 ilike
    assert await _query(dbmaker, keyword="alpha") == {"Alpha 数据分析师"}


async def test_keyword_no_match_returns_empty(dbmaker):
    assert await _query(dbmaker, keyword="不存在的关键词") == set()


async def test_empty_keyword_lists_all(dbmaker):
    assert await _query(dbmaker) == _ALL


async def test_installed_true_only(dbmaker):
    # 仅 delta 未启动 → installed=True 命中其余三行，total=3
    names, total = await _run(dbmaker, installed=True)
    assert names == {"Alpha 数据分析师", "Beta 智能翻译官", "伽马日志审查"}
    assert total == 3


async def test_installed_false_only(dbmaker):
    # installed=False 仅命中 delta（唯一未启动样本行）
    names, total = await _run(dbmaker, installed=False)
    assert names == {"Delta 流程编排"}
    assert total == 1


async def test_page_size_truncates_but_total_full(dbmaker):
    # page_size=2 当页仅 2 行，但 total 仍为过滤命中全量 4；两页合拢 == 全量
    names1, total1 = await _run(dbmaker, page=1, page_size=2)
    assert len(names1) == 2 and total1 == 4
    names2, total2 = await _run(dbmaker, page=2, page_size=2)
    assert len(names2) == 2 and total2 == 4
    assert names1 | names2 == _ALL


async def test_keyword_plus_installed(dbmaker):
    # "走查"仅命中 delta（未启动行）→ 叠加 installed=True 空 / False 命中，total 同步
    names_false, total_false = await _run(dbmaker, keyword="走查", installed=False)
    assert names_false == {"Delta 流程编排"} and total_false == 1
    names_true, total_true = await _run(dbmaker, keyword="走查", installed=True)
    assert names_true == set() and total_true == 0


async def test_page_out_of_range_empty_but_total(dbmaker):
    # page=99 越界 → 当页空，但 total 仍为过滤命中全量 4
    names, total = await _run(dbmaker, page=99, page_size=10)
    assert names == set()
    assert total == 4
