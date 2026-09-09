"""提示词模板加载器 —— DB 存储 + 安全占位符替换。

刻意不使用 Jinja2：非沙箱 Environment 可被 {{ cycler.__init__.__globals__... }}
链利用实现任意代码执行（模板注入 RCE）。仅替换 {{变量名}} 纯标识符占位符。
"""

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.crud.prompt_repository import PromptRepository

_PLACEHOLDER_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def _fill_placeholders(text: str, variables: dict[str, Any]) -> str:
    """仅替换 {{变量名}} 纯标识符占位符；未提供的变量替换为空串。"""
    def _fill(m: re.Match[str]) -> str:
        """占位符替换回调：返回变量值；未提供则替换为空串。"""
        name = m.group(1)
        return str(variables[name]) if name in variables else ""
    return _PLACEHOLDER_RE.sub(_fill, text)


def render_skill_prompt(instructions: str, variables: dict[str, Any]) -> str:
    """安全渲染技能提示词：仅替换 {{变量名}} 占位符，不执行 Jinja 表达式。"""
    return _fill_placeholders(instructions, variables)


def _meta(t: Any) -> dict[str, Any]:
    """模板 ORM 对象 → 元数据字典（不含渲染后内容）。"""
    return {"name": t.name, "code": t.code or "",
            "version": t.version, "description": t.description or "",
            "type": t.type or "system", "variables": t.variables or [],
            "is_active": bool(t.is_active),
            "updated": t.updated_at.strftime("%Y-%m-%d %H:%M") if t.updated_at else ""}


def _render(tpl: Any, vars_dict: dict[str, Any]) -> dict[str, Any]:
    """渲染模板 system_prompt 与 few_shots（安全占位符替换），返回完整模板字典。"""
    system = _fill_placeholders(tpl.system_prompt or "", vars_dict) if tpl.system_prompt else ""
    shots = [{"user": _fill_placeholders(s.get("user", ""), vars_dict),
              "assistant": _fill_placeholders(s.get("assistant", ""), vars_dict)}
             for s in (tpl.few_shots or [])]
    return {"name": tpl.name, "code": tpl.code or "",
            "version": tpl.version, "description": tpl.description or "",
            "type": tpl.type or "system", "system": system, "few_shots": shots,
            "variables": tpl.variables or []}


async def _repo(db: AsyncSession | None) -> PromptRepository:
    """获取 PromptRepository：db 非 None 时直接复用，否则临时新建会话。"""
    if db is not None:
        from src.crud.prompt_repository import PromptRepository
        return PromptRepository(db)
    from src.crud.prompt_repository import PromptRepository
    from src.infra.database import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        return PromptRepository(session)


async def list_templates(db: AsyncSession | None = None, keyword: str = "",
                         prompt_type: str | None = None,
                         page: int | None = None,
                         page_size: int | None = None) -> tuple[list[dict[str, Any]], int]:
    """列出提示词模板元数据（不含渲染内容）；keyword/类型过滤 + 分页可选。

    Args:
        db: 数据库会话（None 时临时新建）。
        keyword: 可选搜索词（名称/描述模糊），为空不过滤。
        prompt_type: 可选类型过滤，None 不过滤。
        page: 页码（1 起），与 page_size 同传才分页。
        page_size: 每页条数，与 page 同传才分页。

    Returns:
        tuple: (模板元数据字典列表, 过滤命中总数)。
    """
    repo = await _repo(db)
    items, total = await repo.list_all(
        keyword=keyword, prompt_type=prompt_type, page=page, page_size=page_size)
    return [_meta(t) for t in items], total


async def load_template(name: str, variables: dict[str, Any] | None = None,
                        db: AsyncSession | None = None) -> dict[str, Any] | None:
    """按名称加载模板并渲染；模板不存在返回 None。

    Args:
        name: 模板名称。
        variables: 占位符变量，未提供的变量替换为空串。
        db: 数据库会话（None 时临时新建）。

    Returns:
        dict | None: 渲染后的模板字典（含 system/few_shots），或 None。
    """
    repo = await _repo(db)
    tpl = await repo.get_by_name(name)
    if not tpl:
        return None
    return _render(tpl, variables or {})


async def render_prompt(name: str, variables: dict[str, Any] | None = None,
                        db: AsyncSession | None = None) -> list[dict[str, Any]] | None:
    """加载模板并转为 OpenAI 消息列表（system + few_shots）。

    Args:
        name: 模板名称。
        variables: 占位符变量。
        db: 数据库会话（None 时临时新建）。

    Returns:
        list[dict] | None: [{"role", "content"}, ...]，模板不存在返回 None。
    """
    tpl = await load_template(name, variables, db)
    if not tpl:
        return None
    msgs = []
    if tpl["system"]:
        msgs.append({"role": "system", "content": tpl["system"]})
    for s in tpl["few_shots"]:
        if s.get("user"):
            msgs.append({"role": "user", "content": s["user"]})
        if s.get("assistant"):
            msgs.append({"role": "assistant", "content": s["assistant"]})
    return msgs
