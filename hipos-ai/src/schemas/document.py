"""知识库文档相关请求模型。"""

from pydantic import BaseModel, Field


class UrlUploadRequest(BaseModel):
    """URL 导入文档请求体。"""

    url: str = Field(min_length=1)


class BulkDeleteRequest(BaseModel):
    """批量删除文档请求体（文档 UUID 列表）。"""

    ids: list[str] = Field(min_length=1, max_length=100)

class DocumentUpdate(BaseModel):
    """更新文档切块参数 —— 字段可选，更新后按新参数重新索引。"""

    chunk_size: int | None = Field(default=None, ge=64, le=8192)
    chunk_overlap: int | None = Field(default=None, ge=0, le=4096)
