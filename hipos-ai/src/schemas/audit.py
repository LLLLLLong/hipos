"""审计日志相关请求模型。"""

from pydantic import BaseModel, Field


class PurgeRule(BaseModel):
    """审计日志清除规则（支持按天数/级别筛选，dry_run 预检）。"""

    older_than_days: int | None = Field(None, ge=1, le=365)
    severity: str | None = Field(None, pattern="^(info|warning|critical)$")
    action: str | None = None
    dry_run: bool = False
