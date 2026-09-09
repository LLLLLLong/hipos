"""RAG 相关请求模型。"""

import uuid

from pydantic import BaseModel, Field, field_validator


class IndexTextRequest(BaseModel):
    """纯文本索引请求体。"""

    text: str = Field(min_length=1, max_length=1_000_000)
    filename: str = Field(default="text", max_length=255)

    @field_validator("filename")
    @classmethod
    def _strip_nonempty(cls, v: str) -> str:
        """去除文件名首尾空白；空白文件名视为非法拒绝。"""
        v = v.strip()
        if not v:
            raise ValueError("filename 不能为空")
        return v


class SearchRequest(BaseModel):
    """RAG 混合检索请求体（可限定集合）。"""

    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    collection_id: uuid.UUID | None = Field(
        default=None, description="限定检索的集合，空=全部文档"
    )


class QueryRequest(BaseModel):
    """RAG 增强生成请求体（检索 + LLM 回答，可限定集合）。"""

    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    collection_id: uuid.UUID | None = Field(
        default=None, description="限定检索的集合，空=全部文档"
    )
