"""技能执行埋点 + stats 转真单测 —— skill_executions 写/读口径。

覆盖：chat inject_skills 命中埋点（去重/无用户跳过/未命中不记）、
workflow agent 技能加载埋点、count_skill_executions 的 since/user 过滤。
共享 hipos_test PG 库（drop_all+create_all 隔离），workflow 路径 monkeypatch AsyncSessionLocal。
"""

import uuid
from datetime import timedelta

import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from src.core.time_utils import utcnow
from src.crud.skill_execution_repository import count_skill_executions, log_skill_executions
from src.infra.database import Base
from src.models.skill import Skill
from src.models.skill_execution import SkillExecution

# ── DB fixture（共享 hipos_test PG 库，drop_all+create_all 隔离） ──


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


def _skill(skill_id: str, name: str, *, prompt: str = "你是助手。",
           installed: bool = True) -> Skill:
    """构造技能行：code 由 skill_id 派生（唯一），installed/active 可指定。"""
    return Skill(skill_id=skill_id, code=skill_id.replace("sk-", "c-"),
                 name=name, system_prompt=prompt,
                 is_installed=installed, is_active=True)


# ── chat 注入埋点（inject_skills） ────────────────────────


async def test_inject_skills_records_chat_execution(_db):
    """@技能命中 → 注入 1 条 system 消息，落 1 条 source=chat 执行记录（含归属）。"""
    from src.services.chat_service import inject_skills

    uid = uuid.uuid4()
    _db.add(_skill("sk-ana", "数据分析"))
    await _db.flush()

    msgs = await inject_skills(
        "帮我 @数据分析 一下", _db, installed_names={"数据分析"}, user_id=uid
    )
    assert msgs and "数据分析" in msgs[0]["content"]

    rows = (await _db.execute(select(SkillExecution))).scalars().all()
    assert len(rows) == 1
    assert rows[0].skill_id == "sk-ana"
    assert rows[0].code == "c-ana"
    assert rows[0].source == "chat"
    assert rows[0].user_id == uid


async def test_inject_skills_dedupes_repeated_mention(_db):
    """同技能多次 @ 只记一条（去重按技能维度）。"""
    from src.services.chat_service import inject_skills

    uid = uuid.uuid4()
    _db.add(_skill("sk-ana", "数据分析"))
    await _db.flush()

    await inject_skills(
        "@数据分析 @数据分析", _db, installed_names={"数据分析"}, user_id=uid
    )
    count = (await _db.execute(
        select(SkillExecution.id).where(SkillExecution.skill_id == "sk-ana")
    )).scalars().all()
    assert len(count) == 1


async def test_inject_skills_no_user_skips_logging(_db):
    """无 user_id（非聊天注入上下文）→ 注入照常但不记埋点。"""
    from src.services.chat_service import inject_skills

    _db.add(_skill("sk-ana", "数据分析"))
    await _db.flush()
    msgs = await inject_skills("@数据分析", _db, installed_names={"数据分析"})
    assert msgs
    total = (await _db.execute(
        select(SkillExecution.id)
    )).scalars().all()
    assert total == []


async def test_inject_skills_not_installed_no_record(_db):
    """已安装集合之外的 @技能不注入也不记录。"""
    from src.services.chat_service import inject_skills

    _db.add(_skill("sk-ana", "数据分析"))
    await _db.flush()
    msgs = await inject_skills(
        "@数据分析", _db, installed_names={"其它技能"}, user_id=uuid.uuid4()
    )
    assert msgs == []
    total = (await _db.execute(
        select(SkillExecution.id)
    )).scalars().all()
    assert total == []


# ── workflow agent 技能加载埋点 ───────────────────────────


async def test_workflow_load_skills_records_execution(db_url, monkeypatch):
    """agent 节点加载技能 → 仅对「已安装且有 prompt」的技能记 workflow 执行。"""
    from src.agent.workflow_executor import _load_skills_prompt

    engine = create_async_engine(db_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    # 种子写入后 patch AsyncSessionLocal 指向同一测试库（函数内部运行时导入）
    async with maker() as seed:
        seed.add_all([
            _skill("sk-a", "技能A"),
            _skill("sk-b", "技能B", prompt=""),      # 空 prompt 不注入
            _skill("sk-c", "技能C", installed=False),  # 未安装不注入
        ])
        await seed.commit()
    monkeypatch.setattr("src.infra.database.AsyncSessionLocal", maker)

    uid = uuid.uuid4()
    prompt = await _load_skills_prompt(
        "agent-1", ["sk-a", "sk-b", "sk-c"], user_id=uid
    )
    assert "技能A" in prompt and "技能B" not in prompt and "技能C" not in prompt

    async with maker() as db:
        rows = (await db.execute(select(SkillExecution))).scalars().all()
    assert len(rows) == 1
    assert rows[0].skill_id == "sk-a"
    assert rows[0].source == "workflow"
    assert rows[0].user_id == uid
    await engine.dispose()


# ── 统计读（count_skill_executions） ──────────────────────


async def test_count_skill_executions_since_and_user(_db):
    """累计口径：since 只算起始之后；user_id 过滤归属用户。"""
    uid_a, uid_b = uuid.uuid4(), uuid.uuid4()
    await log_skill_executions(_db, [
        {"skill_id": "sk-a", "code": "c-a", "source": "chat", "user_id": uid_a},
        {"skill_id": "sk-b", "code": "c-b", "source": "workflow", "user_id": uid_b},
        {"skill_id": "sk-c", "code": "c-c", "source": "chat", "user_id": uid_a},
    ])
    assert await count_skill_executions(_db) == 3
    assert await count_skill_executions(_db, user_id=uid_a) == 2
    assert await count_skill_executions(_db, user_id=uid_b) == 1
    # since = now → 三条 created_at 均晚于 now - 1 天
    since = utcnow() - timedelta(days=1)
    assert await count_skill_executions(_db, since=since) == 3
    assert await count_skill_executions(_db, since=utcnow()) == 0
