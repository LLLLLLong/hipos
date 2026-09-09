"""SkillRepository —— 技能 DB 主存储（唯一事实源）。

技能不再落盘 SKILL.md 镜像；to_skill_md_text 按需序列化为标准 SKILL.md 文本导出。
"""

import re
import uuid as _uuid
from typing import Any

import yaml
from sqlalchemy import func, or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.codegen import generate_biz_code
from src.models.skill import Skill


def _gen_skill_id() -> str:
    """生成唯一技能 ID，格式为 "sk-" + 8 位随机十六进制。

    Returns:
        格式为 sk-xxxxxxxx 的技能 ID 字符串。
    """
    return "sk-" + _uuid.uuid4().hex[:8]


def _normalize_variables(
    variables: list[dict[str, Any]] | list[str] | None,
) -> list[dict[str, Any]]:
    """兼容字符串与 dict 两种变量格式，统一为 {name, type, enabled}。"""
    out = []
    for v in variables or []:
        if isinstance(v, dict) and v.get("name"):
            out.append({"name": v["name"], "type": v.get("type") or "text",
                        "enabled": v.get("enabled", True)})
        elif isinstance(v, str) and v.strip():
            out.append({"name": v.strip(), "type": "text", "enabled": True})
    return out


def _normalize_few_shots(few_shots: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """兼容 {user,assistant} 与 {input,output} 两种格式，DB 统一存 {user,assistant}。"""
    out = []
    for s in few_shots or []:
        if not isinstance(s, dict):
            continue
        user = s.get("user") or s.get("input") or ""
        assistant = s.get("assistant") or s.get("output") or ""
        if user or assistant:
            out.append({"user": user, "assistant": assistant})
    return out


def extract_when_to_use(meta: dict[str, Any], body: str) -> str:
    """从 SKILL.md 源取 when_to_use：优先 frontmatter 键，缺失回落正文 `## 适用场景` 节。

    只按中文节 `## 适用场景` 处理：该节起至下一个 `## ` 标题或文末，strip 后作为字段值；
    正文无该节返回 ""。正文 system_prompt 保持整体原样，不因提取而删节。
    """
    raw = meta.get("when_to_use")
    if isinstance(raw, str) and raw.strip():
        return raw.strip()
    m = re.search(r"(?ms)^##\s*适用场景\s*\n(.*?)(?=^## |\Z)", body)
    return m.group(1).strip() if m else ""


def to_skill_md_text(skill: Skill) -> str:
    """把一条技能序列化为标准 SKILL.md 文本（纯函数，不写磁盘）。

    frontmatter 输出 variables、examples（{input, output} 键）与 when_to_use
    （仅非空才写，避免导出永远带空键），与 POST /api/v1/skills/import 及 loader
    解析格式双向兼容，可再导入回流。

    Args:
        skill: Skill ORM 实例。

    Returns:
        str: `---\n` frontmatter + `# {name}` 标题 + system_prompt 正文。
    """
    doc = {
        "id": skill.skill_id, "name": skill.name,
        "description": skill.description or "",
        "version": skill.version or "1.0", "author": skill.author or "",
        "type": skill.type or "system",
        "variables": _normalize_variables(skill.variables or []),
    }
    wtu = (skill.when_to_use or "").strip()
    if wtu:
        doc["when_to_use"] = wtu
    shots = _normalize_few_shots(skill.few_shots or [])
    if shots:
        doc["examples"] = [
            {"input": s["user"], "output": s["assistant"]} for s in shots
        ]
    fm = yaml.safe_dump(doc, allow_unicode=True, default_flow_style=False, sort_keys=False)
    return f"---\n{fm}---\n# {skill.name}\n\n{(skill.system_prompt or '').strip()}\n"


class SkillRepository:
    """技能 DB 主存储（唯一事实源）。"""

    def __init__(self, db: AsyncSession):
        """初始化技能仓库，DB 为唯一事实源。

        Args:
            db: 异步数据库会话。
        """
        self.db = db

    async def list_all(
        self, keyword: str = "", installed: bool | None = None,
        page: int | None = None, page_size: int | None = None,
    ) -> tuple[list[Skill], int]:
        """列出激活的技能，按名称排序；keyword 模糊匹配、installed 过滤启停，分页可选。

        keyword 非空时按名称/编号/描述/类型/作者任一模糊匹配（ilike 对 NULL 列自然
        不命中，无需单独处理）；installed 非 None 时叠加启停过滤。page/page_size 同传
        才 offset/limit 分页，否则返回过滤全量（供 stats、下拉等全量消费方无感）。
        total 恒为带全部过滤条件的命中总数（不受分页截断），供响应 total / total_pages。

        Args:
            keyword: 可选搜索词，为空则不过滤。
            installed: 可选安装状态过滤，None 不过滤。
            page: 页码（1 起），与 page_size 同传才分页。
            page_size: 每页条数，与 page 同传才分页。

        Returns:
            tuple: (items, total)，items 为当页或全量 Skill 列表，total 为过滤命中总数。
        """
        stmt = select(Skill).where(Skill.is_active.is_(True)).order_by(Skill.name)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(or_(
                Skill.name.ilike(like), Skill.code.ilike(like),
                Skill.description.ilike(like), Skill.type.ilike(like),
                Skill.author.ilike(like),
            ))
        if installed is not None:
            stmt = stmt.where(Skill.is_installed.is_(installed))
        total = (await self.db.execute(
            select(func.count()).select_from(stmt.subquery())
        )).scalar() or 0
        if page is not None and page_size is not None:
            stmt = stmt.offset((page - 1) * page_size).limit(page_size)
        items = list((await self.db.execute(stmt)).scalars().all())
        return items, total

    async def list_installed(self) -> list[Skill]:
        """列出所有已安装且激活的技能。

        Returns:
            Skill 列表。
        """
        r = await self.db.execute(
            select(Skill).where(Skill.is_installed.is_(True), Skill.is_active.is_(True))
        )
        return list(r.scalars().all())

    async def get_by_skill_id(self, skill_id: str) -> Skill | None:
        """按 skill_id 查询单个技能。

        Args:
            skill_id: 技能唯一标识。

        Returns:
            Skill 实例，不存在返回 None。
        """
        r = await self.db.execute(select(Skill).where(Skill.skill_id == skill_id))
        return r.scalar_one_or_none()

    async def create(self, name: str, description: str = "", system_prompt: str = "",
                     when_to_use: str = "", skill_type: str = "system",
                     variables: list[dict[str, Any]] | None = None,
                     few_shots: list[dict[str, Any]] | None = None,
                     author: str = "管理员", installed: bool = True, **_: Any) -> Skill:
        """创建新技能，写入 DB。

        Args:
            name: 技能名称。
            description: 技能描述。
            system_prompt: 系统提示词。
            when_to_use: 适用场景摘要（模型自决何时用该技能）。
            skill_type: 技能类型。
            variables: 变量列表。
            few_shots: Few-shot 示例列表。
            author: 作者名。
            installed: 是否默认安装。

        Returns:
            持久化后的 Skill 实例。
        """
        skill_id = _gen_skill_id()
        code = generate_biz_code("SKL")
        skill = Skill(skill_id=skill_id, code=code,
                      name=name, description=description, author=author,
                      when_to_use=when_to_use,
                      type=skill_type, system_prompt=system_prompt, is_installed=installed,
                      variables=_normalize_variables(variables),
                      few_shots=_normalize_few_shots(few_shots))
        self.db.add(skill)
        await self.db.flush()
        return skill

    async def update(self, skill_id: str, name: str | None = None,
                     description: str | None = None, system_prompt: str | None = None,
                     when_to_use: str | None = None, skill_type: str | None = None,
                     variables: list[dict[str, Any]] | None = None,
                     few_shots: list[dict[str, Any]] | None = None, **_: Any) -> Skill | None:
        """更新技能信息，仅更新传入的非 None 字段。

        Args:
            skill_id: 技能唯一标识。
            name: 新名称。
            description: 新描述。
            system_prompt: 新系统提示词。
            when_to_use: 适用场景摘要（None 不更新）。
            skill_type: 新类型。
            variables: 新变量列表。
            few_shots: 新 Few-shot 示例列表。

        Returns:
            更新后的 Skill 实例，不存在返回 None。
        """
        skill = await self.get_by_skill_id(skill_id)
        if not skill:
            return None
        variables = _normalize_variables(variables) if variables is not None else None
        few_shots = _normalize_few_shots(few_shots) if few_shots is not None else None
        for k, v in {"name": name, "description": description, "type": skill_type,
                     "system_prompt": system_prompt, "when_to_use": when_to_use,
                     "variables": variables, "few_shots": few_shots}.items():
            if v is not None:
                setattr(skill, k, v)
        await self.db.flush()
        return skill

    async def delete(self, skill_id: str) -> bool:
        """硬删除技能。

        Args:
            skill_id: 技能唯一标识。

        Returns:
            True 表示删除成功，False 表示不存在。
        """
        skill = await self.get_by_skill_id(skill_id)
        if not skill:
            return False
        await self.db.delete(skill)
        await self.db.flush()
        return True

    async def toggle_install(self, skill_id: str) -> tuple[bool, Skill | None]:
        """原子切换——WHERE 条件防竞态。"""
        skill = await self.get_by_skill_id(skill_id)
        if not skill:
            return False, None
        new_state = not skill.is_installed
        await self.db.execute(
            sql_update(Skill)
            .where(Skill.skill_id == skill_id, Skill.is_installed == skill.is_installed)
            .values(is_installed=new_state)
        )
        await self.db.flush()
        skill.is_installed = new_state
        return new_state, skill
