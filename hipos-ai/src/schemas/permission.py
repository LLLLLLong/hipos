"""权限管理相关请求模型。"""

from pydantic import BaseModel, Field


class CreateRoleRequest(BaseModel):
    """创建角色请求体（含初始权限 code 列表）。"""

    name: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=255)
    permissions: list[str] = Field(default_factory=list)
