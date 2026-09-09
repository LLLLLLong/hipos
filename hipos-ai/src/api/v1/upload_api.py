"""文件上传 API。

POST /api/v1/upload → 上传文件（10MB 限制，支持 txt/md/pdf/csv/Office/图片）
"""

import logging
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from src.api.deps import get_current_user
from src.core.upload_config import (
    ALLOWED_UPLOAD_EXT,
    MAX_UPLOAD_SIZE,
    UPLOAD_DIR,
    validate_upload,
)
from src.models.user import User
from src.rag.file_utils import safe_filename

router = APIRouter(prefix="/upload", tags=["upload"])
logger = logging.getLogger(__name__)

# ── 频控：每用户 60 秒窗口 5 次（内存时间窗，单进程够用）──
_RATE_LIMIT_PER_MINUTE = 5
_UPLOAD_HISTORY: dict[str, deque[float]] = defaultdict(deque)


def _check_rate_limit(user: User) -> None:
    """按用户滑动窗口限流，超限拒绝并保留窗口内记录。"""
    now = time.monotonic()
    window = _UPLOAD_HISTORY[str(user.id)]
    while window and now - window[0] >= 60:
        window.popleft()
    if len(window) >= _RATE_LIMIT_PER_MINUTE:
        raise HTTPException(status_code=429, detail="上传太频繁，请稍后再试")
    window.append(now)


@router.post("")
async def upload_file(
    file: UploadFile,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """上传文件用于对话附件。"""
    _check_rate_limit(user)
    ext = Path(file.filename or "unknown").suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXT:
        raise HTTPException(status_code=400, detail=f"不支持的文件格式: {ext}")

    try:
        data = bytearray()
        while chunk := await file.read(1024 * 1024):
            data.extend(chunk)
            if len(data) > MAX_UPLOAD_SIZE:
                raise HTTPException(status_code=413, detail="文件不能超过 10MB")
        if not data:
            raise HTTPException(status_code=400, detail="文件内容为空")
        validate_upload(file.filename or "upload", bytes(data))

        safe_name = safe_filename(file.filename or "upload")
        (UPLOAD_DIR / safe_name).write_bytes(data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except HTTPException:
        raise
    except Exception:
        logger.exception("文件上传失败")
        raise HTTPException(status_code=500, detail="上传失败，请稍后再试") from None

    return {
        "url": f"/uploads/{safe_name}",
        "filename": safe_name,
        "size": len(data),
        "type": ext.lstrip("."),
    }
