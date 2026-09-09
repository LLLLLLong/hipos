"""文件工具 —— 纯函数集合（无 DB 依赖）。

从 document_repository 拆分而来：multipart 文件名还原/安全化、文本提取、大小格式化。
"""

import uuid
from pathlib import Path

from src.rag.loader import document_loader


def fix_filename(name: str) -> str:
    """还原 multipart 上传文件名乱码。

    python-multipart 把 Content-Disposition 的 filename 按 latin-1 解码，而中文
    Windows 浏览器发送的是 UTF-8/GBK 原始字节，导致中文文件名变乱码
    （UTF-8 字节→'å®¢æ'，GBK 字节→'¿Í·þÖª'）。将 latin-1 字符还原为字节后，
    依次尝试按 UTF-8 / GBK 重解码还原中文；非乱码文件名保持原样。

    Args:
        name: 后端收到的原始文件名。

    Returns:
        还原后的文件名。
    """
    if not name:
        return name
    # 无 latin-1 补充区字符（U+0080-U+00FF）说明不是乱码
    if not any(0x80 <= ord(c) <= 0xFF for c in name):
        return name
    try:
        raw = name.encode("latin-1")
    except UnicodeEncodeError:
        return name  # 已含中文等非 latin-1 字符，非乱码
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue  # 当前编码解码失败 → 尝试下一种，均失败回退原名
    return name


def safe_filename(name: str) -> str:
    """生成安全的存储文件名，防止路径遍历攻击。

    Args:
        name: 原始文件名，可能包含路径分隔符。

    Returns:
        完整 UUID（128bit）前缀 + 原始文件名基名的安全文件名。
    """
    # Path.name 在 Posix 下不剥反斜杠，先统一转正斜杠再取基名，防 Windows 路径穿越
    name = name.replace("\\", "/")
    return f"{uuid.uuid4().hex}_{Path(name).name or 'upload'}"


def extract_text(filepath: Path) -> str:
    """从文件路径提取文本内容，优先使用 document_loader，失败时回退到 UTF-8 读取。

    Args:
        filepath: 待提取文本的文件路径。

    Returns:
        提取到的文本内容（最多 100000 字符），提取失败返回空字符串。
    """
    try:
        return document_loader.load(str(filepath)).page_content[:100000]
    except Exception:
        # 专用 loader 失败（如二进制/未知格式）→ 回退 UTF-8 粗读，属设计容错
        try:
            text = filepath.read_text(encoding="utf-8", errors="replace")[:100000]
            # 二进制文件被当作文本解码会残留 NUL 字节，PostgreSQL text 列拒绝写入（0x00 非法）
            return "" if "\x00" in text else text
        except Exception:
            return ""  # 回退读取也失败 → 返回空文本，不阻断上传


def fmt_size(b: int) -> str:
    """将字节数格式化为人类可读的大小字符串。

    Args:
        b: 字节数。

    Returns:
        格式化后的大小字符串，如 "1.5 MB"、"256 KB"、"42 B"。
    """
    for divisor, unit in [(1024 * 1024, "MB"), (1024, "KB")]:
        if b >= divisor:
            return f"{b / divisor:.1f} {unit}"
    return f"{b} B"
