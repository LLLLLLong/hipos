"""提示词 API —— DB 存储 + 安全占位符替换（防模板注入 RCE）。

GET    /api/v1/prompts              → 列出模板（分页可选 + type/q 过滤）
GET    /api/v1/prompts/{name}       → 模板详情 + 渲染
POST   /api/v1/prompts/{name}/render → 渲染模板
POST   /api/v1/prompts              → 创建模板
PUT    /api/v1/prompts/{name}       → 更新模板
DELETE /api/v1/prompts/{name}       → 删除模板
POST   /api/v1/prompts/import       → 批量导入 YAML/Markdown
GET    /api/v1/prompts/{name}/history → 版本历史
"""

import logging
import re
from math import ceil
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import get_current_user, get_optional_user, require_permission
from src.crud.prompt_repository import PromptRepository
from src.infra.database import get_db
from src.models.user import User
from src.prompts.loader import list_templates, load_template, render_prompt
from src.schemas.prompt import ImportRequest, PromptData

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/prompts", tags=["prompts"])
_AUTH = Depends(get_optional_user)


def _api(pt: Any) -> dict[str, Any]:
    """将提示词模板 ORM 对象转换为 API 响应字典。"""
    return {"name": pt.name, "code": pt.code or "",
            "version": pt.version, "description": pt.description or "",
            "type": pt.type or "system", "system": pt.system_prompt or "",
            "few_shots": pt.few_shots or [], "variables": pt.variables or [],
            "is_active": bool(pt.is_active)}

# ── 查询 ──────────────────────────────────────────────

@router.get("")
async def get_prompts(q: str = Query("", max_length=100),
                      prompt_type: str | None = Query(None, alias="type"),
                      page: int | None = Query(None, ge=1),
                      page_size: int | None = Query(None, ge=1, le=100),
                      db: AsyncSession = Depends(get_db),
                      _user: User | None = _AUTH) -> dict[str, Any]:
    """GET /api/v1/prompts — 列出提示词模板（分页可选 + type/q 过滤）。

    q 非空时按名称/描述任一模糊匹配；type 非空时过滤模板类型。page/page_size 同传时
    服务端分页并附 page/page_size/total_pages；不传 page 维持全量返回（顶层恒为
    templates/total，模板下拉等全量消费方无感）。

    Args:
        q: 可选搜索词（名称/描述模糊），为空则不过滤。
        prompt_type: 可选类型过滤（system/fewshot/tool），None 不过滤。
        page: 页码（1 起），与 page_size 同传才生效。
        page_size: 每页条数（1-100），与 page 同传才生效。
        db: 数据库会话。
        _user: 当前用户（可选认证）。

    Returns:
        dict: 恒含 templates 列表与 total 命中数；分页请求时追加 page/page_size/total_pages。
    """
    items, total = await list_templates(
        db, keyword=q, prompt_type=prompt_type, page=page, page_size=page_size)
    resp: dict[str, Any] = {"templates": items, "total": total}
    if page is not None and page_size is not None:
        resp.update({"page": page, "page_size": page_size,
                     "total_pages": ceil(total / page_size)})
    return resp

@router.get("/{name}")
async def get_prompt(name: str, db: AsyncSession = Depends(get_db),
                     _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """GET /api/v1/prompts/{name} — 获取指定提示词模板详情。

    Args:
        name: 模板名称。
        db: 数据库会话。
        _user: 当前用户（必需认证）。

    Returns:
        dict: 模板的完整信息（含 system_prompt、few_shots、variables 等）。
    """
    tpl = await load_template(name, db=db) or _not_found(name)
    return tpl

@router.post("/{name}/render")
async def render(name: str, variables: dict[str, str] | None = None,
                 db: AsyncSession = Depends(get_db),
                 _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """POST /api/v1/prompts/{name}/render — 安全占位符渲染提示词模板。

    Args:
        name: 模板名称。
        variables: 模板变量键值对，默认为空字典。
        db: 数据库会话。
        _user: 当前用户（必需认证）。

    Returns:
        dict: 包含渲染后 messages 列表的响应。
    """
    return {"messages": await render_prompt(name, variables or {}, db=db) or _not_found(name)}

# ── CRUD ──────────────────────────────────────────────

@router.post("", status_code=201)
async def create_prompt(
    data: PromptData, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("prompt", "write")),
) -> dict[str, Any]:
    """POST /api/v1/prompts — 创建新提示词模板。

    Args:
        data: 模板创建请求体（name、description、version、type、system_prompt 等）。
        db: 数据库会话。
        _user: 当前用户（可选认证）。

    Returns:
        dict: 新创建模板的 API 表示。
    """
    repo = PromptRepository(db)
    if await repo.get_by_name(data.name):
        raise HTTPException(status_code=409, detail="模板已存在")
    return _api(await repo.create(data.model_dump()))

@router.put("/{name}")
async def update_prompt(
    name: str, data: PromptData, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("prompt", "write")),
) -> dict[str, Any]:
    """PUT /api/v1/prompts/{name} — 更新指定提示词模板。

    Args:
        name: 模板名称（路径参数）。
        data: 模板更新请求体。
        db: 数据库会话。
        _user: 当前用户（可选认证）。

    Returns:
        dict: 更新后模板的 API 表示。
    """
    pt = await PromptRepository(db).update(
        name, {**data.model_dump(exclude_unset=True), "name": data.name}
    )
    return _api(pt) if pt else _not_found(name)

@router.delete("/{name}")
async def delete_prompt(
    name: str, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("prompt", "write")),
) -> dict[str, Any]:
    """DELETE /api/v1/prompts/{name} — 删除指定提示词模板。

    Args:
        name: 模板名称。
        db: 数据库会话。
        _user: 当前用户（可选认证）。

    Returns:
        dict: 包含 deleted 标志和 name 的确认响应。
    """
    if not await PromptRepository(db).delete(name):
        _not_found(name)
    return {"deleted": True, "name": name}

def _not_found(name: str) -> NoReturn:
    """抛出 404 异常，提示模板不存在。"""
    raise HTTPException(status_code=404, detail=f"模板 '{name}' 不存在")

# ── 导入 ──────────────────────────────────────────────

def _parse_markdown(text: str) -> list[dict[str, Any]]:
    """从 Markdown 解析提示词： # 名称 / ## Variables / ## System / ## Examples。"""
    docs = []
    for part in re.split(r'\n(?=# (?!##)|\Z)', text):
        nm = re.match(r'^#\s+(.+)', part.strip())
        if not nm:
            continue
        doc: dict[str, Any] = {"name": nm.group(1).strip(), "variables": [], "system": "",
               "description": "", "few_shots": [], "version": "1.0",
               "type": "system"}
        body = part[nm.end():]
        dm = re.match(r'\s*> *(.*)', body)
        if dm:
            doc["description"] = dm.group(1).strip()
            body = body[dm.end():]

        for sec in re.split(r'\n(?=## )', body):
            m = re.match(r'##\s+(.+)', sec.strip())
            if not m:
                continue
            key, val = m.group(1).strip().lower(), sec[m.end():].strip()
            if key == 'variables':
                doc["variables"] = [
                    v.strip().lstrip('- ') for v in val.split('\n')
                    if v.strip().startswith('-')
                ]
            elif key == 'system':
                doc["system"] = val
            elif key in ('examples', 'few_shots', 'few-shots'):
                for ex in re.split(r'\n(?=\*\*)', val):
                    u = re.match(r'\*\*User:\*\*\s*(.*)', ex.strip(), re.DOTALL)
                    a = re.match(r'\*\*Assistant:\*\*\s*(.*)', ex.strip(), re.DOTALL)
                    if u:
                        doc["few_shots"].append({"user": u.group(1).strip(), "assistant": ""})
                    elif a and doc["few_shots"]:
                        doc["few_shots"][-1]["assistant"] = a.group(1).strip()
        docs.append(doc)
    return docs


@router.post("/import")
async def import_prompts(
    data: ImportRequest, db: AsyncSession = Depends(get_db),
    _user: User = Depends(require_permission("prompt", "write")),
) -> dict[str, Any]:
    """POST /api/v1/prompts/import — 从 YAML / Markdown 批量导入提示词模板。

    先尝试 YAML 解析，失败后回退到 Markdown 解析。已存在的模板名会被跳过。

    Args:
        data: 导入请求体，含 yaml 字段（YAML 或 Markdown 文本）。
        db: 数据库会话。
        _user: 当前用户（可选认证）。

    Returns:
        dict: 包含 created 和 skipped 计数的响应。
    """
    text = data.yaml
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="请提供内容")

    import yaml
    docs = []
    try:
        parsed = list(yaml.safe_load_all(text))
        docs = [d for d in parsed if isinstance(d, dict) and "name" in d]
    except Exception:
        logger.warning("提示词导入 YAML 解析失败，回退 Markdown 解析: %s", exc_info=True)

    if not docs:
        docs = _parse_markdown(text)

    repo = PromptRepository(db)
    created = skipped = 0
    for doc in docs:
        name = doc["name"].strip()
        if await repo.get_by_name(name):
            skipped += 1
            continue
        # 过滤非法 few-shot 元素：仅保留 dict（.get 对缺键优雅回退，非 dict 才抛 AttributeError）
        doc["few_shots"] = [s for s in (doc.get("few_shots") or []) if isinstance(s, dict)]
        await repo.create({"system_prompt": doc.get("system", ""), **doc})
        created += 1
    return {"created": created, "skipped": skipped}

# ── 版本历史（预留）───────────────────────────────────

@router.get("/{name}/history")
async def prompt_history(name: str, db: AsyncSession = Depends(get_db),
                         _user: User = Depends(get_current_user)) -> dict[str, Any]:
    """GET /api/v1/prompts/{name}/history — 提示词模板版本历史（预留接口）。

    Args:
        name: 模板名称。
        db: 数据库会话。
        _user: 当前用户（必需认证）。

    Returns:
        dict: 包含 name、versions 列表和 note 说明的响应。
    """
    return {"name": name, "versions": [], "note": "版本历史功能规划中"}
