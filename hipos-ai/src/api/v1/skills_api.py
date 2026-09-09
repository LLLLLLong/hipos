"""技能管理 API —— DB 主存储。

GET    /api/v1/skills                → 列出技能（分页可选；支持 q 搜索 + installed 启停过滤）
GET    /api/v1/skills/stats          → 统计概览
POST   /api/v1/skills                → 创建技能
POST   /api/v1/skills/import         → 从 SKILL.md 导入
GET    /api/v1/skills/{id}           → 技能详情
PUT    /api/v1/skills/{id}           → 更新技能
DELETE /api/v1/skills/{id}           → 删除技能
POST   /api/v1/skills/{id}/install   → 切换安装
GET    /api/v1/skills/{id}/export    → 导出单技能为 SKILL.md
GET    /api/v1/skills/{id}/resources/{name} → 资源文件
"""

import logging
import re
from math import ceil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_optional_user, require_permission
from src.core.time_utils import start_of_today
from src.crud.skill_execution_repository import count_skill_executions
from src.crud.skill_repository import (
    SkillRepository,
    _normalize_variables,
    extract_when_to_use,
    to_skill_md_text,
)
from src.infra.database import get_db
from src.models.skill import Skill
from src.models.user import User
from src.schemas.skill import CreateSkillRequest
from src.skills.loader import load_resource

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/skills", tags=["skills"])
_AUTH = Depends(get_optional_user)
_SKILL_TYPES = ("system", "fewshot", "tool")


def _api(s: Skill) -> dict[str, Any]:
    """将技能 ORM 对象转换为 API 响应字典。"""
    return {"id": s.skill_id, "code": s.code or "",
            "name": s.name, "version": s.version,
            "description": s.description or "", "when_to_use": s.when_to_use or "",
            "type": s.type or "system",
            "author": s.author or "", "installed": s.is_installed,
            "tags": s.tags or [], "variables": _normalize_variables(s.variables or []),
            "created_at": s.created_at.isoformat() if s.created_at else ""}


# ── 列表 + 详情 + 统计 ──────────────────────────────────

@router.get("")
async def get_skills(q: str = Query("", max_length=100),
                     installed: bool | None = Query(None),
                     page: int | None = Query(None, ge=1),
                     page_size: int | None = Query(None, ge=1, le=100),
                     db: AsyncSession = Depends(get_db),
                     _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/skills — 列出技能（分页可选 + installed 过滤）。

    q 非空时按名称/编号/描述/类型/作者任一模糊匹配；installed 非空时过滤启停。
    page/page_size 同传时服务端分页并附 page/page_size/total_pages；不传 page 维持
    全量返回（顶层恒为 skills/total，下拉等全量消费方无感）。

    Args:
        q: 可选搜索词，为空则不过滤。
        installed: 可选启停过滤（True=已启动/False=已关闭），None 不过滤。
        page: 页码（1 起），与 page_size 同传才生效。
        page_size: 每页条数（1-100），与 page 同传才生效。

    Returns:
        dict: 恒含 skills 列表与 total 命中数；分页请求时追加 page/page_size/total_pages。
    """
    items, total = await SkillRepository(db).list_all(
        keyword=q, installed=installed, page=page, page_size=page_size)
    resp: dict[str, Any] = {"skills": [_api(s) for s in items], "total": total}
    if page is not None and page_size is not None:
        resp.update({"page": page, "page_size": page_size,
                     "total_pages": ceil(total / page_size)})
    return resp


@router.get("/stats")
async def skills_stats(db: AsyncSession = Depends(get_db),
                       _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/skills/stats — 技能统计概览。

    Returns:
        dict: 包含 total、installed、official、community、today_executions 计数的响应。
    """
    repo = SkillRepository(db)
    active, _ = await repo.list_all()  # page=None → 过滤全量，total 与 len(active) 恒等
    installed = await repo.list_installed()
    # 今日执行 = skill_executions 当日（UTC 零点起，与全站"今日"口径一致）计数
    today_executions = await count_skill_executions(db, since=start_of_today())
    return {"total": len(active), "installed": len(installed),
            "official": sum(1 for s in active if s.author == "官方"),
            "community": sum(1 for s in active if s.author != "官方"),
            "today_executions": today_executions}


@router.get("/{identifier}")
async def get_skill(identifier: str, db: AsyncSession = Depends(get_db),
                    _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/skills/{id} — 获取技能详情。

    Args:
        identifier: 技能的唯一标识符（skill_id）。
        db: 数据库会话。

    Returns:
        dict: 技能完整信息，含 system_prompt、few_shots、variables 等字段。
    """
    skill = await SkillRepository(db).get_by_skill_id(identifier)
    if skill:
        d = _api(skill)
        d.update({"system": skill.system_prompt or "", "few_shots": skill.few_shots or [],
                   "variables": _normalize_variables(skill.variables or [])})
        return d
    raise HTTPException(status_code=404, detail=f"技能 '{identifier}' 不存在")


@router.get("/{skill_id}/export")
async def export_skill(skill_id: str, db: AsyncSession = Depends(get_db),
                       _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/skills/{id}/export — 导出单技能为可再导入的 SKILL.md 文本。

    Args:
        skill_id: 技能的唯一标识符。
        db: 数据库会话。

    Returns:
        dict: {"filename": "{name}.SKILL.md", "content": SKILL.md 文本}。
    """
    skill = await SkillRepository(db).get_by_skill_id(skill_id)
    if not skill:
        raise HTTPException(status_code=404, detail=f"技能 '{skill_id}' 不存在")
    return {"filename": f"{skill.name}.SKILL.md", "content": to_skill_md_text(skill)}


# ── CRUD ────────────────────────────────────────────────

@router.post("", status_code=201)
async def create_skill(
    data: CreateSkillRequest, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("skill", "write")),
) -> dict[str, Any]:
    """POST /api/v1/skills — 创建新技能。

    Args:
        data: 技能创建请求体（name、description、type、system_prompt、variables、few_shots）。
        db: 数据库会话。

    Returns:
        dict: 新创建技能的 API 表示。
    """
    p = data.model_dump()
    existing = await db.execute(select(Skill.name).where(Skill.name == p["name"]))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"技能「{p['name']}」已存在")
    return _api(await SkillRepository(db).create(
        name=p["name"], description=p["description"],
        when_to_use=p["when_to_use"], skill_type=p["type"],
        system_prompt=p["system_prompt"], variables=p["variables"], few_shots=p["few_shots"]))


@router.put("/{skill_id}")
async def update_skill(
    skill_id: str, data: CreateSkillRequest,
    db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("skill", "write")),
) -> dict[str, Any]:
    """PUT /api/v1/skills/{id} — 更新技能。

    Args:
        skill_id: 技能的唯一标识符。
        data: 技能更新请求体。
        db: 数据库会话。

    Returns:
        dict: 更新后技能的 API 表示。
    """
    p = data.model_dump()
    skill = await SkillRepository(db).update(
        skill_id, name=p["name"], description=p["description"],
        when_to_use=p["when_to_use"], skill_type=p["type"],
        system_prompt=p["system_prompt"], variables=p["variables"], few_shots=p["few_shots"])
    if not skill:
        raise HTTPException(status_code=404, detail=f"技能 '{skill_id}' 不存在")
    return _api(skill)


@router.delete("/{skill_id}")
async def delete_skill(
    skill_id: str, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("skill", "write")),
) -> dict[str, Any]:
    """DELETE /api/v1/skills/{id} — 删除技能。

    Args:
        skill_id: 技能的唯一标识符。
        db: 数据库会话。

    Returns:
        dict: 包含 deleted 标志和 name 的确认响应。
    """
    if not await SkillRepository(db).delete(skill_id):
        raise HTTPException(status_code=404, detail=f"技能 '{skill_id}' 不存在")
    return {"deleted": True, "name": skill_id}


@router.post("/{skill_id}/install")
async def install(skill_id: str, db: AsyncSession = Depends(get_db),
                  _user: User = Depends(require_permission("skill", "write"))) -> dict[str, Any]:
    """POST /api/v1/skills/{id}/install — 切换技能安装状态。

    Args:
        skill_id: 技能的唯一标识符。
        db: 数据库会话。

    Returns:
        dict: 包含 installed 状态和 id 的响应。
    """
    ok, skill = await SkillRepository(db).toggle_install(skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail=f"技能 '{skill_id}' 不存在")
    return {"installed": ok, "id": skill_id}


# ── 导入 + 资源 ─────────────────────────────────────────

@router.post("/import", status_code=201)
async def import_skill(
    file: UploadFile, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("skill", "write")),
) -> dict[str, Any]:
    """POST /api/v1/skills/import — 从 SKILL.md / YAML 文件导入技能。

    解析文件中的 YAML frontmatter 作为元数据，正文作为 system_prompt。
    支持 .md、.yaml、.yml 格式，文件大小不超过 10MB。

    Args:
        file: 上传的技能定义文件。
        db: 数据库会话。

    Returns:
        dict: 新导入技能的 API 表示。
    """
    import yaml

    ext = Path(file.filename or "").suffix.lower()
    if ext not in {".md", ".yaml", ".yml"}:
        raise HTTPException(status_code=400, detail="仅支持 .md / .yaml / .yml 文件")

    raw = await file.read()
    if len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="文件不能超过 10MB")

    text = raw.decode("utf-8", errors="replace")
    name = Path(file.filename or "unknown").stem

    # 解析 YAML frontmatter 或全文
    meta = {}
    fm = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    target = fm.group(1) if fm else text
    try:
        parsed = yaml.safe_load(target)
        if isinstance(parsed, dict):
            meta = parsed
    except Exception:
        logger.warning("技能导入 YAML 解析失败: %s", file.filename)

    body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", text, count=1, flags=re.DOTALL).strip()

    # 元数据强转 str 防 YAML 类型注入；名称校验空与长度（DB 列 String(64)）
    raw_name = meta.get("name")
    skill_name = raw_name if isinstance(raw_name, str) else name
    skill_name = skill_name.strip()
    if not skill_name:
        raise HTTPException(status_code=400, detail="技能名称不能为空")
    if len(skill_name) > 64:
        raise HTTPException(status_code=400, detail="技能名称不能超过 64 字符")
    existing = await db.execute(select(Skill.name).where(Skill.name == skill_name))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail=f"技能「{skill_name}」已存在")

    type_val = meta.get("type")
    skill_type = type_val if isinstance(type_val, str) and type_val in _SKILL_TYPES else "system"
    variables = meta.get("variables") if isinstance(meta.get("variables"), list) else []
    examples = meta.get("examples") if isinstance(meta.get("examples"), list) else []
    skill = await SkillRepository(db).create(
        name=skill_name,
        description=str(meta.get("description", "")),
        when_to_use=extract_when_to_use(meta, body),
        author=str(meta.get("author", "管理员"))[:128],
        skill_type=skill_type,
        system_prompt=body,
        variables=variables,
        few_shots=examples,
    )
    return _api(skill)


@router.get("/{name}/resources/{resource_name}")
async def get_resource(name: str, resource_name: str,
                       _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/skills/{name}/resources/{resource_name} — 获取技能资源文件内容。

    Args:
        name: 技能名称。
        resource_name: 资源文件名。

    Returns:
        dict: 包含 resource_name 和 content 的响应。
    """
    content = load_resource(name, resource_name)
    if not content:
        raise HTTPException(status_code=404, detail=f"资源 '{resource_name}' 不存在")
    return {"name": resource_name, "content": content}
