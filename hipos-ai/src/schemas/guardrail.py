"""Guardrails 安全扫描相关请求模型。"""

from pydantic import BaseModel, Field

from src.core.guardrails import MAX_INPUT_LENGTH


class SecurityScanRequest(BaseModel):
    """Guardrails 注入扫描/脱敏请求体。"""

    text: str = Field(max_length=MAX_INPUT_LENGTH)
