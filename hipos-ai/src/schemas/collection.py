"""知识库集合相关请求模型。"""

import uuid
from typing import Literal

from pydantic import BaseModel, Field

PrincipalKind = Literal["api_key", "agent_sa"]


class CollectionAccessItem(BaseModel):
    """集合授权项 —— 一个外部主体（API Key / Agent SA）。"""

    principal_kind: PrincipalKind
    principal_id: uuid.UUID


class CollectionAccessUpdate(BaseModel):
    """覆盖式更新集合授权请求 —— items 为完整目标授权列表。"""

    items: list[CollectionAccessItem] = Field(default_factory=list, max_length=200)


class CollectionCreate(BaseModel):
    """创建集合请求体 —— 名称必填，描述可选。"""

    name: str = Field(min_length=1, max_length=128)
    description: str = Field(default="", max_length=1024)


class CollectionUpdate(BaseModel):
    """更新集合请求体 —— 字段均可选，仅更新传入字段。"""

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=1024)
    is_active: bool | None = None
