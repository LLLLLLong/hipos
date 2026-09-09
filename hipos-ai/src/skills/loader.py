"""技能文件系统加载器 —— 解析 SKILL.md（仅回退用）。"""

from pathlib import Path

SKILLS_DIR = Path(__file__).parent.parent.parent / "skills"


def load_resource(skill_name: str, resource_name: str) -> str | None:
    """读取技能资源文件；路径必须落在技能目录的 resources 子目录内。

    防路径遍历：skill_name / resource_name 经 resolve 后必须分别处于
    SKILLS_DIR 与 skill 的 resources 目录内。is_relative_to 按路径组件判定，
    杜绝 `..`/绝对路径逃逸与字符串前缀误判（如 skill-A 误命中 skill-AB）。
    """
    if not skill_name or not resource_name:
        return None
    root = SKILLS_DIR.resolve()
    skill_dir = (root / skill_name).resolve()
    if not skill_dir.is_relative_to(root) or skill_dir == root:
        return None
    res = (skill_dir / "resources" / resource_name).resolve()
    if not res.is_relative_to(skill_dir / "resources") or not res.is_file():
        return None
    return res.read_text(encoding="utf-8")
