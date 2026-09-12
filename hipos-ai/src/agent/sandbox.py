"""受限 Python 执行沙箱 —— 数据分析 Agent 的代码执行环境。

⚠️ 演示级防护，生产建议改用容器隔离（Docker / gVisor / Firecracker）：
AST 静态检查只能拦截"语法可见"的危险操作，无法防御 importlib 等变种绕过。
本模块仅用于可控演示场景。

职责：
- run_python: 子进程执行代码（stdin 传码、硬超时、输出截断、产物登记）
- file_read / file_write: 工作区受限读写（防 ../ 路径逃逸）
"""

import ast
import logging
import os
import subprocess
import sys
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# 当前请求的工作区（agent 模式编排时注入，工具函数从上下文读取）
workspace_var: ContextVar[Path] = ContextVar("analysis_workspace", default=Path("."))

MAX_OUTPUT = 64 * 1024  # stdout/stderr 各自截断上限
DEFAULT_TIMEOUT = 30  # 秒

# AST 黑名单：系统/网络模块 + 直接文件访问名
_FORBIDDEN_MODULES = {"os", "subprocess", "sys", "socket", "urllib", "requests", "ftplib"}
_FORBIDDEN_NAMES = {"__import__", "open"}

# 支持 .svg：模型在沙箱缺 matplotlib 时会降级自绘 SVG 图（浏览器 <img> 可直接渲染）
_ARTIFACT_SUFFIXES = (".png", ".svg", ".py")

# 中文字体兜底：模型绘图代码常不设 rcParams，matplotlib 默认 DejaVu Sans 无中文字形，
# 图内中文标题/轴标签/图例会渲染成方块；unicode_minus 不关则负号同样缺失字形。
# 候选表必须跨平台：Windows 命中雅黑/黑体，Linux 容器命中文泉驿（见 Dockerfile 装的
# fonts-wqy-zenhei）——只写 Windows 字体名会让容器静默落到 DejaVu Sans 继续渲染方块。
_FONT_BOOTSTRAP = (
    "import matplotlib\n"
    "matplotlib.rcParams['font.sans-serif'] = "
    "['Microsoft YaHei', 'SimHei', 'WenQuanYi Zen Hei', 'Noto Sans CJK SC', 'DejaVu Sans']\n"
    "matplotlib.rcParams['axes.unicode_minus'] = False\n"
)


@dataclass
class SandboxResult:
    """一次沙箱执行的输出。"""

    stdout: str
    stderr: str
    exit_code: int
    artifacts: list[str] = field(default_factory=list)


def _check_safe(code: str) -> None:
    """AST 静态检查：拒绝危险 import 与直接文件访问，命中即抛 ValueError（不执行）。

    Args:
        code: 待执行的 Python 代码。

    Raises:
        ValueError: 代码含被禁用的模块/名称，或语法错误（消息固定，不透出细节）。
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        raise ValueError("代码语法错误") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in _FORBIDDEN_MODULES:
                    raise ValueError("代码包含被禁用的模块")
        elif isinstance(node, ast.ImportFrom):
            if node.module and node.module.split(".")[0] in _FORBIDDEN_MODULES:
                raise ValueError("代码包含被禁用的模块")
        elif isinstance(node, ast.Name) and node.id in _FORBIDDEN_NAMES:
            raise ValueError("代码包含被禁用的操作")


def _uses_matplotlib(code: str) -> bool:
    """代码是否引入 matplotlib：决定是否注入中文字体配置（防图内中文变方块）。"""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
            a.name == "matplotlib" or a.name.startswith("matplotlib.")
            for a in node.names
        ):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.module.startswith("matplotlib")
        ):
            return True
    return False


def _snapshot(workspace: Path) -> set[str]:
    """收集工作区当前文件名集合（用于执行前后 diff 出产物）。

    Args:
        workspace: 工作区目录。

    Returns:
        set[str]: 文件名集合；目录不可读时返回空集。
    """
    try:
        return {p.name for p in workspace.iterdir() if p.is_file()}
    except OSError:
        return set()  # 目录不可读时按无产物处理，静默属预期


def run_python(code: str, workspace: Path, timeout: int = DEFAULT_TIMEOUT) -> SandboxResult:
    """在独立解释器进程执行代码并返回输出。

    Args:
        code: 待执行代码（stdin 传入，规避 -c 引号转义）。
        workspace: 工作区目录，作为 cwd 并注入 WORKSPACE 环境变量。
        timeout: 硬超时秒数，超时终止子进程。

    Returns:
        SandboxResult: stdout/stderr 各截断 64KB，exit_code，以及工作区新增产物
            （*.png / *.py 文件名列表）。内部异常返回固定消息，不透出路径/堆栈。
    """
    try:
        _check_safe(code)
    except ValueError as exc:
        logger.warning("沙箱代码被拦截: %s", exc)
        return SandboxResult(stdout="", stderr=str(exc), exit_code=-1)

    # 中文字体兜底：见 _FONT_BOOTSTRAP 注释，模型代码在 rcParams 之前执行
    if _uses_matplotlib(code):
        code = _FONT_BOOTSTRAP + code

    before = _snapshot(workspace)
    # 剥离敏感环境变量（API Key / Secret / Token），防止沙箱进程继承
    base_env = {
        k: v for k, v in os.environ.items()
        if not any(flag in k.upper() for flag in ("KEY", "SECRET", "TOKEN"))
    }
    env = {**base_env, "WORKSPACE": str(workspace), "PYTHONIOENCODING": "utf-8"}
    try:
        proc = subprocess.run(
            [sys.executable, "-"],
            input=code.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            cwd=str(workspace),
            env=env,
        )
        stdout = proc.stdout.decode("utf-8", errors="replace")[:MAX_OUTPUT]
        stderr = proc.stderr.decode("utf-8", errors="replace")[:MAX_OUTPUT]
        exit_code = proc.returncode
    except subprocess.TimeoutExpired:
        logger.warning("沙箱代码超时: workspace=%s", workspace)
        return SandboxResult(stdout="", stderr=f"执行超时（{timeout}s），已终止", exit_code=-1)
    except Exception:
        logger.exception("沙箱执行异常 workspace=%s", workspace)
        return SandboxResult(stdout="", stderr="沙箱执行失败", exit_code=-1)

    artifacts = sorted(
        name for name in (_snapshot(workspace) - before) if name.endswith(_ARTIFACT_SUFFIXES)
    )
    return SandboxResult(stdout=stdout, stderr=stderr, exit_code=exit_code, artifacts=artifacts)


def _resolve_in_workspace(path: str, workspace: Path) -> Path:
    """解析工作区内路径，拒绝 ../ 逃逸或绝对路径越界。

    Args:
        path: 用户提供的相对路径。
        workspace: 工作区根目录。

    Returns:
        Path: 解析后的绝对路径（确保在工作区内）。

    Raises:
        ValueError: 路径解析后超出工作区。
    """
    root = workspace.resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise ValueError("路径超出工作区")
    return target


def file_read(path: str, workspace: Path) -> str:
    """读取工作区文本文件（UTF-8）；二进制文件（Excel/图片等）返回引导提示而非乱码。

    Args:
        path: 工作区内相对路径。
        workspace: 工作区根目录。

    Returns:
        str: 文本内容；二进制文件返回「用 python_exec 解析」引导；异常返回固定错误。
    """
    try:
        target = _resolve_in_workspace(path, workspace)
        data = target.read_bytes()
        if b"\x00" in data:
            return (
                "错误：文件是二进制格式（Excel/图片等），file_read 无法直接读取；"
                "请用 python_exec 调用 pandas（read_excel 等）解析"
            )
        return data.decode("utf-8", errors="replace")
    except Exception:
        logger.warning("file_read 失败: path=%s", path, exc_info=True)
        return "错误：文件不存在或不可读"


def file_write(path: str, content: str, workspace: Path) -> str:
    """写入文本文件到工作区（自动建父目录）。

    Args:
        path: 工作区内相对路径。
        content: 文件内容。
        workspace: 工作区根目录。

    Returns:
        str: 成功提示或固定错误消息（不透出细节）。
    """
    try:
        target = _resolve_in_workspace(path, workspace)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"已写入 {target.name}（{len(content)} 字符）"
    except Exception:
        logger.warning("file_write 失败: path=%s", path, exc_info=True)
        return "错误：写入文件失败"
