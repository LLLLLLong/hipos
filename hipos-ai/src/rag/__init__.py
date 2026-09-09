"""RAG 管道 —— 文档加载 → 分块 → 向量化 → 混合检索 → 增强生成。

- 文档加载器 (PDF/Word/MD/HTML/txt/网页)
- 文本分块器 (固定长度 + 递归字符 + 语义分块)
- 向量化接口 (OpenAI embedding + 本地 hash 兜底 + 批量处理, httpx 直连)
- 混合检索器 (BM25 关键词 + 向量语义检索, 索引/向量持久化到 document_chunks 表)
"""

from typing import Any

from .embedder import Embedder, LocalEmbedder, OpenAIEmbedder, get_embedder
from .loader import Document, DocumentLoader, load_document, load_url
from .retriever import BM25Retriever, HybridRetriever, VectorStore
from .splitter import RecursiveCharacterSplitter, TextSplitter

try:  # qdrant-client 缺失时保持降级可用（与 retriever 一致）
    from .vector_store_qdrant import QdrantVectorStore
except ImportError:
    # 降级为 None；import 已声明同名符号，需忽略 no-redef
    QdrantVectorStore: Any = None  # type: ignore[no-redef]

__all__ = [
    "Document",
    "DocumentLoader",
    "load_document",
    "load_url",
    "TextSplitter",
    "RecursiveCharacterSplitter",
    "Embedder",
    "LocalEmbedder",
    "OpenAIEmbedder",
    "get_embedder",
    "HybridRetriever",
    "VectorStore",
    "BM25Retriever",
    "QdrantVectorStore",
]
