"""上传配置与内容校验 —— 对话附件与知识库文档共用的单一来源。

消除 upload.py 与 document_repository 两套漂移配置，大小上限、
扩展名白名单、存储目录统一在此定义。
validate_upload 做扩展名白名单 + 文件头魔数双检查，防仅扩展名欺骗。
"""

from pathlib import Path

MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10MB：对话附件与知识库文档统一上限

# 白名单：纯文档/图片 + Office，剔除可执行 web 类型（html/htm/svg/json 同源直出可执行脚本）
# txt/md/csv 无专用解析器，走 extract_text 的 UTF-8 回退读取（见 loader.extract_text），可接受
ALLOWED_UPLOAD_EXT = {
    ".txt", ".md", ".pdf", ".csv",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".png", ".jpg", ".jpeg", ".gif",
}

UPLOAD_DIR = Path(__file__).parent.parent.parent / "uploads"  # hipos-ai/uploads
UPLOAD_DIR.mkdir(exist_ok=True)

ORPHAN_TTL_HOURS = 24  # 孤儿文件（无未删除文档引用）保留时长，超时由启动任务清理

# 二进制/图片文件头魔数（扩展名白名单的二次校验）
# OOXML（docx/xlsx/pptx）同为 ZIP 容器，共用 PK\x03\x04 魔数；
# 旧二进制格式 doc/xls/ppt 为 OLE2 复合文档，共用 D0CF11E0A1B11AE1 魔数
_BINARY_MAGIC = {
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".gif": b"GIF8",  # GIF87a / GIF89a 共用前缀
    ".pdf": b"%PDF-",
    ".docx": b"PK\x03\x04",
    ".xlsx": b"PK\x03\x04",
    ".pptx": b"PK\x03\x04",
    ".doc": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
    ".xls": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
    ".ppt": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
}
_TEXT_EXTS = {".txt", ".md", ".csv"}


def validate_upload(filename: str, data: bytes) -> None:
    """校验上传内容与扩展名匹配：二进制/图片查文件头魔数，文本类做 UTF-8 解码。

    Args:
        filename: 原始文件名（取扩展名用）。
        data: 文件内容字节。

    Raises:
        ValueError: 魔数不匹配或非 UTF-8 文本（消息固定，调用方转 400）。
    """
    ext = Path(filename).suffix.lower()
    magic = _BINARY_MAGIC.get(ext)
    if magic:
        if not data.startswith(magic):
            raise ValueError("文件内容与扩展名不匹配")
        return
    if ext in _TEXT_EXTS:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("文本文件必须为 UTF-8 编码") from None
