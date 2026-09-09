"""Guardrails 安全 API。

POST /api/v1/security/scan   → 扫描输入是否存在注入风险
POST /api/v1/security/sanitize → 脱敏输入
GET  /api/v1/security/patterns  → 查看当前注入模式库
"""

from typing import Any

from fastapi import APIRouter, Depends

from src.api.deps import get_admin_user, get_current_user
from src.core.guardrails import (
    INJECTION_PATTERNS,
    MAX_INPUT_LENGTH,
    SENSITIVE_PATTERNS,
    sanitize,
    scan_injection,
)
from src.models.user import User
from src.schemas.guardrail import SecurityScanRequest

router = APIRouter(prefix="/security", tags=["security"])


@router.post("/scan")
async def security_scan(
    request: SecurityScanRequest,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """[POST /api/v1/security/scan] 扫描输入文本是否存在提示词注入风险。

    Args:
        request: 请求体，含待扫描文本 text。
        user: 当前登录用户。

    Returns:
        dict: 扫描结果，含是否安全、匹配的模式等字段。
    """
    text = request.text
    result = scan_injection(text)
    return result.to_dict()


@router.post("/sanitize")
async def security_sanitize(
    request: SecurityScanRequest,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """[POST /api/v1/security/sanitize] 对输入文本进行脱敏处理，移除敏感信息。

    Args:
        request: 请求体，含待脱敏文本 text。
        user: 当前登录用户。

    Returns:
        dict: 含 original（原文截断至 200 字符）、cleaned（脱敏后文本）、
        redacted_fields（被脱敏字段列表）。
    """
    text = request.text
    cleaned, redacted = sanitize(text)
    return {"original": text[:200], "cleaned": cleaned[:200], "redacted_fields": redacted}


@router.get("/patterns")
async def get_patterns(
    user: User = Depends(get_admin_user),
) -> dict[str, int]:
    """[GET /api/v1/security/patterns] 查看当前注入模式库统计信息（仅管理员可访问）。

    Args:
        user: 当前登录用户（需管理员权限）。

    Returns:
        dict: 含 injection_patterns 数量、sensitive_patterns 数量、max_input_length。
    """
    return {
        "injection_patterns": len(INJECTION_PATTERNS),
        "sensitive_patterns": len(SENSITIVE_PATTERNS),
        "max_input_length": MAX_INPUT_LENGTH,
    }
