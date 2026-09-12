"""摘要图表渲染 —— 读取 agent 写入工作区的 report_data.json，模板渲染 PNG 落回工作区。

v1「摘要内嵌图」机制：模型在分析轮把想展示的序列写成机器可读摘要（含图型标签），
agent 循环结束后由本模块串行渲染成 PNG 写回工作区；渲染结果被既有 artifact 扫描
（*.png/*.py）自动拾取，走既有持久化与 artifact SSE 链路。react_agent / 前端 /
工具注册均不感知本模块。

健壮性约定：文件缺失、JSON 畸形、type 不支持、单图渲染异常——一律跳过该图并记日志，
绝不抛出，保证正文与主流程不受影响（模型漏写摘要 = 静默无图的可接受降级）。
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

# matplotlib 属 demo 可选依赖（非 pyproject 硬依赖）：缺失时整模块降级为空渲染，
# 绝不让 import 失败拖垮 chat_service 的导入链。Agg 无头后端：服务端串行渲染
# 不依赖显示环境（Windows 无 GUI / CI 均能出图），须在 pyplot 导入前生效。
os.environ.setdefault("MPLBACKEND", "Agg")
try:
    import matplotlib.pyplot as plt
except Exception:  # pragma: no cover - matplotlib 未安装时整模块降级
    plt = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

REPORT_DIGEST = "report_data.json"  # 模型写入的图表摘要文件名（工作区内）
_SUPPORTED_TYPES = ("bar", "line", "pie")  # 支持图型
_MAX_CHARTS = 3  # 单次最多渲染图数（防模型写超多系列拖慢返回）
_MAX_POINTS = 50  # 单系列点数上限，超出均匀降采样
_BAR_COLOR = "#5b8ff9"  # 统一单色（antd 蓝），克制不花哨
_SAFE_KEY_RE = re.compile(r"[^\w.-]")


async def render_digest_charts(workspace: Path) -> list[str]:
    """渲染工作区 report_data.json 内全部系列为 PNG，返回成功生成的文件名列表。

    契约：{"series": {"<图表键>": {"type": "bar|line|pie", "x": [...], "y": [...],
    "title": "..."}}}。缺失 / 畸形 / type 不支持 / 单图失败 → 静默跳过（无图降级）。

    Args:
        workspace: agent 临时工作区目录。

    Returns:
        list[str]: 成功渲染并落盘的 PNG 文件名列表（≤3，_scan_artifacts 据此拾取）。
    """
    if plt is None:  # matplotlib 未安装：整体降级，返回空
        return []
    payload = _load_digest(workspace)
    series = payload.get("series") if isinstance(payload, dict) else None
    if not isinstance(series, dict) or not series:
        return []
    _configure_fonts()
    rendered: list[str] = []
    for key, spec in series.items():
        if len(rendered) >= _MAX_CHARTS:
            break
        try:
            name = _render_one(workspace, len(rendered), str(key), spec)
        except Exception:  # 单图渲染异常：跳过该图，不影响其它系列与主流程
            logger.warning("摘要图渲染失败: key=%s", key, exc_info=True)
            continue
        if name:
            rendered.append(name)
    return rendered


def _load_digest(workspace: Path) -> dict[str, Any]:
    """读取摘要文件并做顶层类型校验；缺失 / 畸形 → 空 dict（不抛）。"""
    try:
        raw = json.loads((workspace / REPORT_DIGEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _configure_fonts() -> None:
    """注入中文字体（与沙箱绘图同套候选表）并允许负号字形。

    候选表跨平台：Windows 命中雅黑/黑体，Linux 容器命中文泉驿（见 Dockerfile 装的
    fonts-wqy-zenhei）。全缺时 matplotlib 自动回退默认字体并告警（不抛），符合静默降级约定。
    """
    assert plt is not None
    plt.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "WenQuanYi Zen Hei",
        "Noto Sans CJK SC",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False


def _safe_key(key: str) -> str:
    """键转安全文件名片段：中文保留、路径分隔符/Windows 非法字符替换为 _。"""
    cleaned = _SAFE_KEY_RE.sub("_", key)
    return cleaned or "series"


def _downsample(x: list[Any], y: list[Any]) -> tuple[list[Any], list[Any]]:
    """x/y 同步均匀降采样到 ≤_MAX_POINTS：超长序列等距取点，保留趋势轮廓。"""
    if len(y) <= _MAX_POINTS:
        return x, y
    step = (len(y) + _MAX_POINTS - 1) // _MAX_POINTS  # 向上取整，保证采样后不超上限
    return x[::step], y[::step]


def _render_one(workspace: Path, index: int, key: str, spec: Any) -> str | None:
    """渲染单个系列为 PNG 落盘，返回文件名；数据不可成图 → None（跳过不计配额）。

    Args:
        workspace: 工作区目录。
        index: 已成功渲染的序号（决定文件名前缀，保证不覆盖且可读）。
        key: 系列键（用于文件名与标题兜底）。
        spec: 该系列的图表规格 dict。

    Returns:
        str | None: 生成的文件名；type 不支持 / y 缺失时返回 None。
    """
    if not isinstance(spec, dict):
        return None
    kind = spec.get("type")
    if kind not in _SUPPORTED_TYPES:
        return None
    y = spec.get("y")
    if not isinstance(y, list) or not y:  # y 缺失或为空无法成图
        return None
    x = spec.get("x")
    if not isinstance(x, list) or len(x) != len(y):
        x = [str(i + 1) for i in range(len(y))]  # x 缺失/长度不齐 → 退化为序号轴
    x, y = _downsample([str(v) for v in x], y)
    title = str(spec.get("title") or key)[:40]
    filename = f"chart_{index}_{_safe_key(key)}.png"
    fig, ax = plt.subplots(figsize=(6, 3.6))
    try:
        _plot(kind, ax, x, y)
        ax.set_title(title, fontsize=11)
        fig.tight_layout()
        fig.savefig(workspace / filename)
    finally:
        plt.close(fig)  # 无论成败关闭 figure，防渲染句柄累积
    return filename


def _plot(kind: str, ax: Any, x: list[Any], y: list[Any]) -> None:
    """按图型在给定 axes 上绘制（bar/line 单色描点；pie 带百分比标签）。"""
    if kind == "bar":
        ax.bar(x, y, color=_BAR_COLOR)
    elif kind == "line":
        ax.plot(x, y, color=_BAR_COLOR, marker="o", linewidth=2)
    else:  # pie
        ax.pie(y, labels=x, autopct="%1.1f%%")
