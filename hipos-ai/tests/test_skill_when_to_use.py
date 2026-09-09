"""D10 技能 when_to_use 适用场景语义 —— 字段落库/导出/运行时注入。

覆盖：extract_when_to_use（frontmatter 键优先、`## 适用场景` 节回落、无节留空）、
仓库 create 透传、to_skill_md_text 仅非空导出 + 正文保留、chat inject_skills
与 workflow _load_skills_prompt 注入含"适用场景"行（空值不加行）。
共享 hipos_test PG 库（drop_all+create_all 隔离），workflow 路径 monkeypatch AsyncSessionLocal。
"""

import uuid

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.infra.database import Base
from src.models.skill import Skill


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


def _skill(skill_id: str, name: str, *, when_to_use: str = "") -> Skill:
    """构造技能行：code 由 skill_id 派生（唯一）；when_to_use 可指定。"""
    return Skill(skill_id=skill_id, code=skill_id.replace("sk-", "c-"),
                 name=name, system_prompt="你是助手。", when_to_use=when_to_use,
                 is_installed=True, is_active=True)


# ── 提取纯函数（import 路径共用） ────────────────────────


def test_extract_when_to_use_frontmatter_wins_over_section():
    """frontmatter 带 when_to_use 键 → 取键值，忽略正文节。"""
    from src.crud.skill_repository import extract_when_to_use

    meta = {"name": "数据分析", "when_to_use": "用户要求统计汇总时"}
    body = "# 数据分析\n\n## 适用场景\n正文回落不应被取到。\n"
    assert extract_when_to_use(meta, body) == "用户要求统计汇总时"


def test_extract_when_to_use_falls_back_to_section():
    """无 frontmatter 键 → 回落正文 `## 适用场景` 节（至下一标题/文末）。"""
    from src.crud.skill_repository import extract_when_to_use

    body = (
        "# 数据分析\n\n"
        "## 适用场景\n当用户需要统计汇总时应使用此技能。\n\n"
        "## 使用方式\n调用统计接口。\n"
    )
    assert extract_when_to_use({}, body) == "当用户需要统计汇总时应使用此技能。"


def test_extract_when_to_use_no_section_returns_empty():
    """正文无 `## 适用场景` 节且无键 → 留空串（不报错）。"""
    from src.crud.skill_repository import extract_when_to_use

    assert extract_when_to_use({}, "# 标题\n普通正文无节。") == ""
    assert extract_when_to_use({"when_to_use": ""}, "# 标题\n") == ""


# ── 仓库 create 透传落库 ─────────────────────────────────


async def test_repo_create_persists_when_to_use(_db):
    """import 等价路径：extract 值传入 repo.create → DB 列正确落库。"""
    from src.crud.skill_repository import SkillRepository, extract_when_to_use

    meta = {"name": "数据分析", "when_to_use": "用户要求统计汇总时"}
    body = "# 数据分析\n\n## 适用场景\n用户要统计。\n"
    skill = await SkillRepository(_db).create(
        name=meta["name"], description="d", when_to_use=extract_when_to_use(meta, body))
    await _db.flush()
    row = (await _db.execute(
        select(Skill).where(Skill.skill_id == skill.skill_id)
    )).scalar_one()
    assert row.when_to_use == "用户要求统计汇总时"


# ── 导出（to_skill_md_text） ─────────────────────────────


def test_export_when_to_use_roundtrip():
    """非空 when_to_use → frontmatter 含该键、正文保留；空 → 不带键。"""
    import re

    import yaml

    from src.crud.skill_repository import extract_when_to_use, to_skill_md_text

    s = Skill(skill_id="sk-w1", code="SKL-W1", name="数据分析",
              system_prompt="# 数据分析\n\n## 适用场景\n统计时用。\n指令体。",
              when_to_use="统计汇总时使用")
    text = to_skill_md_text(s)
    assert "统计时用。" in text  # 正文节保留，不被删
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    assert m
    meta = yaml.safe_load(m.group(1))
    assert meta["when_to_use"] == "统计汇总时使用"
    body = text[m.end():]
    # 导出回流：extract 从导出的 frontmatter 键还原
    assert extract_when_to_use(meta, body) == "统计汇总时使用"

    s2 = Skill(skill_id="sk-w2", code="SKL-W2", name="无场景",
               system_prompt="指令", when_to_use="")
    assert "when_to_use" not in to_skill_md_text(s2)


# ── chat 注入（inject_skills） ───────────────────────────


async def test_inject_skills_appends_when_to_use_line(_db):
    """技能激活注入：when_to_use 非空 → 输出含"适用场景"行；空 → 不加行。"""
    from src.services.chat_service import inject_skills

    _db.add_all([
        _skill("sk-ana", "数据分析", when_to_use="统计汇总类问题时"),
        _skill("sk-tr", "翻译助手"),
    ])
    await _db.flush()

    msgs = await inject_skills("@数据分析", _db, installed_names={"数据分析"})
    content = msgs[0]["content"]
    assert "适用场景：统计汇总类问题时" in content
    assert "[技能「数据分析」已激活]" in content
    assert content.endswith("你是助手。")

    msgs2 = await inject_skills("@翻译助手", _db, installed_names={"翻译助手"})
    assert "适用场景" not in msgs2[0]["content"]


# ── workflow 加载（_load_skills_prompt） ──────────────────


async def test_workflow_skills_prompt_includes_when_to_use(db_url, monkeypatch):
    """agent 节点加载：非空 when_to_use 的技能插适用行，空的不插。"""
    from src.agent.workflow_executor import _load_skills_prompt

    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with maker() as seed:
        seed.add_all([
            _skill("sk-a", "技能A", when_to_use="场景甲"),
            _skill("sk-b", "技能B"),
        ])
        await seed.commit()
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", maker)

    prompt = await _load_skills_prompt("agent-1", ["sk-a", "sk-b"], user_id=uuid.uuid4())
    assert "技能A" in prompt and "技能B" in prompt
    assert "适用场景：场景甲" in prompt
    assert prompt.count("适用场景") == 1  # 仅 sk-a 带场景，sk-b 不加行
    await engine.dispose()
