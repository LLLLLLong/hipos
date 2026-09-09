"""文档加载器 —— 支持 6 种格式 + 网页抓取。

每个 Document 对象包含 page_content 和 metadata。
metadata 记录来源、格式、位置等信息，供下游溯源标注。
"""

import ipaddress
import logging
import re
import socket
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)
_MAX_URL_BYTES = 5 * 1024 * 1024  # 网页抓取大小上限 5MB，防内存放大


@dataclass
class Document:
    """结构化文档 —— RAG 管道的基本数据单元。"""
    page_content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid.uuid4()))


class DocumentLoader:
    """统一文档加载器 —— 根据文件扩展名自动选择解析器。"""

    _handlers: dict[str, Callable[[Path], str]] = {}

    def register(self, ext: str, handler: Callable[[Path], str]) -> None:
        """注册文件扩展名对应的加载处理器。

        Args:
            ext: 文件扩展名（含点号），如 ".txt"、".pdf"。
            handler: 接收文件路径、返回文本内容的可调用对象。
        """
        self._handlers[ext] = handler

    def load(self, filepath: str) -> Document:
        """根据文件扩展名自动选择处理器加载文档。

        Args:
            filepath: 待加载文件的路径字符串。

        Returns:
            包含文本内容和元数据的 Document 对象。

        Raises:
            ValueError: 文件扩展名未注册对应处理器时抛出。
        """
        path = Path(filepath)
        ext = path.suffix.lower()
        if ext not in self._handlers:
            raise ValueError(f"不支持的文件格式: {ext}（支持的格式: {list(self._handlers)}）")

        handler = self._handlers[ext]
        content = handler(path)
        return Document(
            page_content=content,
            metadata={
                "source": str(path.absolute()),
                "filename": path.name,
                "format": ext.lstrip("."),
                "size": path.stat().st_size,
            },
        )


def _load_txt(path: Path) -> str:
    """纯文本加载 —— 自动检测编码。"""
    for enc in ["utf-8", "gbk", "latin-1"]:
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_text(encoding="utf-8", errors="replace")


def _load_md(path: Path) -> str:
    """Markdown 加载（保留原文格式用于渲染）。"""
    return _load_txt(path)


def _load_html(path: Path) -> str:
    """HTML 加载 —— 提取纯文本，移除标签和脚本。"""
    text = _load_txt(path)
    # 移除 script/style 标签
    text = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', text, flags=re.DOTALL | re.IGNORECASE)
    # 移除所有 HTML 标签
    text = re.sub(r'<[^>]+>', ' ', text)
    # 合并空白
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def _load_pdf(path: Path) -> str:
    """PDF 文本提取 —— 需要 pip install pypdf。"""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        parts = []
        for page in reader.pages:
            text = page.extract_text()
            if text:
                parts.append(text)
        return "\n\n".join(parts)
    except ImportError:
        raise ImportError("PDF 加载需要 pypdf 库：pip install pypdf") from None


def _load_docx(path: Path) -> str:
    """Word 文档提取 —— 需要 pip install python-docx。"""
    try:
        from docx import Document as DocxDoc
        doc = DocxDoc(str(path))
        return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
    except ImportError:
        raise ImportError("Word 加载需要 python-docx 库：pip install python-docx") from None


def _load_xlsx(path: Path) -> str:
    """Excel (.xlsx) 提取 —— 需要 pip install openpyxl，逐 sheet 输出单元格文本。"""
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ImportError("Excel 加载需要 openpyxl 库：pip install openpyxl") from None
    wb = load_workbook(str(path), read_only=True, data_only=True)
    parts = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            values = [v for v in row if v is not None]
            if values:
                rows.append("\t".join(str(v) for v in values))
        if rows:
            parts.append(f"[{ws.title}]\n" + "\n".join(rows))
    return "\n\n".join(parts)


def _load_xls(path: Path) -> str:
    """Excel (.xls 旧格式) 提取 —— 需要 pip install xlrd（openpyxl 不支持 .xls）。"""
    try:
        import xlrd
    except ImportError:
        raise ImportError("Excel 加载需要 xlrd 库：pip install xlrd") from None
    wb = xlrd.open_workbook(str(path))
    parts = []
    for sheet in wb.sheets():
        rows = []
        for r in range(sheet.nrows):
            cells = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
            if any(cells):
                rows.append("\t".join(cells))
        if rows:
            parts.append(f"[{sheet.name}]\n" + "\n".join(rows))
    return "\n\n".join(parts)


def _resolve_ips(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """解析域名到 IP 列表；DNS 失败返回空（由下游请求报错兜底）。"""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return []
    ips = []
    for info in infos:
        try:
            ips.append(ipaddress.ip_address(info[4][0]))
        except ValueError:
            continue
    return ips


def _validate_public_url(url: str) -> None:
    """SSRF 防护：仅允许公网 http/https，拒绝内网/环回/链路本地/组播/未指定地址。

    与 workflow_executor._validate_url 逻辑一致，额外解析主机名 ——
    域名能解析到内网 IP 时同样拦截。重定向后的最终 host 由调用方再次校验。
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL 仅支持 http/https")
    host = parsed.hostname or ""
    if not host:
        raise ValueError("URL 缺少主机名")
    if host.lower() in {"localhost", "0.0.0.0"}:
        raise ValueError("禁止访问本机地址")
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        ips = _resolve_ips(host)
    for ip in ips:
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified \
                or ip.is_multicast or ip.is_reserved:
            raise ValueError("禁止访问内网地址")


async def load_url(url: str) -> Document:
    """从网页抓取文本内容（SSRF 防护：仅公网 http/https，禁内网，超 5MB 截断）。"""
    _validate_public_url(url)
    try:
        import httpx
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            resp = await client.get(url)
            # 重定向后最终 host 可能已变化，需再次校验（防跳转到内网）
            _validate_public_url(str(resp.url))
            resp.raise_for_status()
            # 响应大小上限：Content-Length 超过 5MB 直接拒绝，其余读入后截断告警
            content_length = resp.headers.get("content-length")
            if (
                content_length
                and content_length.isdigit()
                and int(content_length) > _MAX_URL_BYTES
            ):
                raise ValueError("网页内容超过 5MB，拒绝抓取")
            text = resp.text
            if len(text) > _MAX_URL_BYTES:
                text = text[:_MAX_URL_BYTES]
                logger.warning("网页内容超过 5MB，已截断: %s", url)
    except ImportError:
        raise ImportError("网页加载需要 httpx 库") from None

    # 剥离 script/style 标签，避免页面脚本内容污染正文
    text = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'[ \t]+', ' ', text)
    text = re.sub(r'\n\s*\n', '\n\n', text).strip()

    return Document(
        page_content=text,
        metadata={"source": url, "format": "web"},
    )


# 全局加载器，预注册支持的格式
document_loader = DocumentLoader()
document_loader.register(".txt", _load_txt)
document_loader.register(".md", _load_md)
document_loader.register(".html", _load_html)
document_loader.register(".htm", _load_html)
document_loader.register(".pdf", _load_pdf)
document_loader.register(".docx", _load_docx)
document_loader.register(".xlsx", _load_xlsx)
document_loader.register(".xls", _load_xls)


def load_document(filepath: str) -> Document:
    """便捷函数：加载文件为 Document。"""
    return document_loader.load(filepath)
