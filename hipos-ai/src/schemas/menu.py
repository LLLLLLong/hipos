"""菜单管理相关请求模型。"""

from pydantic import BaseModel, Field


class MenuCreate(BaseModel):
    """创建菜单请求体。"""

    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=64)
    path: str = Field(min_length=1, max_length=128)
    icon: str = Field(default="", max_length=64)
    # "0"=顶级哨兵，否则为父菜单 id 的 uuid 字符串
    parent_id: str = Field(default="0", max_length=36)
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True


class MenuUpdate(BaseModel):
    """更新菜单请求体（字段可选）。

    注意：parent_id 为 None 表示"不修改父级"（model_dump(exclude_none=True)
    会将其排除），绝不能在未传该字段时把节点误归顶级。
    """

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=64)
    path: str | None = Field(default=None, min_length=1, max_length=128)
    icon: str | None = Field(default=None, max_length=64)
    parent_id: str | None = Field(default=None, max_length=36)
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None


class MenuReorder(BaseModel):
    """菜单批量排序请求体（按 codes 顺序排）。"""

    codes: list[str] = Field(min_length=1, max_length=50)
