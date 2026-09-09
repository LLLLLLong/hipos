"""RAG 管道编排器 —— 一站式索引 + 查询 + 增强生成。

索引与向量持久化到 document_chunks 表，内存索引重启后懒加载恢复。
"""

import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.gateway.llm import get_gateway
from src.infra.database import AsyncSessionLocal
from src.models.document import Document as DocumentORM
from src.models.document_chunk import DocumentChunk

from .embedder import Embedder, get_embedder
from .loader import Document, load_document
from .rerank import rerank as rerank_results
from .retriever import HybridRetriever
from .splitter import RecursiveCharacterSplitter

# 全局统一分块配置 —— 文档未指定切块参数时的默认回退（512/64）
SPLITTER = RecursiveCharacterSplitter(chunk_size=512, chunk_overlap=64)

# 全局索引写锁 —— 同步落库索引与 document_repository 后台索引共用，
# 串行化 retriever 内存写（add/remove），防并发索引相互覆盖。
INDEX_LOCK = asyncio.Lock()

# 索引进度回调每批嵌入的块数 —— 与 embedder.batch_size 对齐，避免单批过大
_INDEX_BATCH = 20

logger = logging.getLogger(__name__)


def _splitter_for(
    chunk_size: int | None = None, chunk_overlap: int | None = None
) -> RecursiveCharacterSplitter:
    """按文档切块参数构造分块器，未指定时回退全局 SPLITTER。"""
    if chunk_size is None or chunk_overlap is None:
        return SPLITTER
    return RecursiveCharacterSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def _chunk_doc(chunk: DocumentChunk, filename: str) -> Document:
    """按 document_chunks 行构建 Document —— id 约定 doc_id_chunk_序号（与索引路径一致）。"""
    return Document(
        page_content=chunk.content,
        metadata={
            "source": filename,
            "chunk_index": chunk.chunk_index,
            "doc_id": str(chunk.doc_id),
        },
        id=f"{chunk.doc_id}_chunk_{chunk.chunk_index}",
    )


class RAGPipeline:
    """RAG 管道 —— 文档索引 + 混合检索 + 上下文增强生成。

    Usage:
        rag = RAGPipeline()
        await rag.index_file("/path/to/doc.pdf")
        answer, sources = await rag.query("这个文档讲了什么？")
    """

    def __init__(
        self,
        use_compression: bool = False,
        max_context_tokens: int = 2048,
        embedder: Embedder | None = None,
    ):
        """RAG 管道。

        Args:
            use_compression: 是否启用上下文压缩
            max_context_tokens: 压缩后的最大 context token 数
            embedder: 自定义 Embedder（不传则自动选择）
        """
        self._embedder = embedder or get_embedder()
        self.retriever = HybridRetriever(embedder=self._embedder)
        self.splitter = SPLITTER
        self.use_compression = False  # 压缩功能预留

        # ── 懒加载：首次查询/索引时从 document_chunks 恢复内存索引 ──
        self._load_lock = asyncio.Lock()
        self._loaded = False

        # ── 检索缓存 ─────────────────────────────────────
        # key → (results, timestamp)
        self._query_cache: dict[str, tuple[list[dict[str, Any]], float]] = {}
        self._cache_max_size = 128
        self._cache_ttl = settings.rag_cache_ttl  # 秒，默认 300

    async def _ensure_loaded(self) -> None:
        """首次调用时从 document_chunks 表恢复索引（Lock 串行化，幂等）。

        BM25 始终从正文重建（统一来源）；向量按模式：Qdrant 持久化无需恢复，
        内存模式从 embedding 列恢复。Qdrant 模式不读 embedding 列（降低启动开销）。
        """
        async with self._load_lock:
            if self._loaded:
                return
            async with AsyncSessionLocal() as db:
                rows = (
                    await db.execute(
                        select(DocumentChunk, DocumentORM.filename)
                        .join(DocumentORM, DocumentChunk.doc_id == DocumentORM.id)
                        .where(DocumentORM.is_deleted.is_(False))
                        .order_by(DocumentChunk.chunk_index)
                    )
                ).all()
            use_qdrant = self.retriever.uses_qdrant
            docs: list[Document] = []
            vectors: list[list[float]] = []
            for chunk, filename in rows:
                if use_qdrant:
                    # Qdrant 模式：向量索引在 Qdrant，只取正文重建 BM25
                    docs.append(_chunk_doc(chunk, filename))
                    continue
                vec = json.loads(chunk.embedding) if chunk.embedding else None
                if vec is None:
                    continue  # 无向量行跳过（不应出现）
                docs.append(_chunk_doc(chunk, filename))
                vectors.append(vec)
            await self.retriever.restore_from_db(docs, vectors)
            self._loaded = True
            logger.info("RAG 索引从 DB 恢复: %d chunks", len(docs))

    # ── 缓存管理 ──────────────────────────────────────────

    def _cache_key(self, query: str, top_k: int, sources: set[str] | None) -> str:
        """缓存 key —— query + top_k + sources 的 hash，防集合过滤串库。"""
        raw = f"{query}|{top_k}|{sorted(sources) if sources else ''}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()

    def _cache_get(self, query: str, top_k: int,
                   sources: set[str] | None) -> list[dict[str, Any]] | None:
        """查询缓存，TTL 内命中返回结果，否则返回 None。"""
        key = self._cache_key(query, top_k, sources)
        if key not in self._query_cache:
            return None
        results, ts = self._query_cache[key]
        if time.time() - ts > self._cache_ttl:
            del self._query_cache[key]
            return None
        return results

    def _cache_set(self, query: str, top_k: int,
                   sources: set[str] | None, results: list[dict[str, Any]]) -> None:
        """写入缓存，超出 max_size 时淘汰最老的 1/4。"""
        key = self._cache_key(query, top_k, sources)
        self._query_cache[key] = (results, time.time())

        # 淘汰策略：按时间排序，删除最老的 1/4
        if len(self._query_cache) > self._cache_max_size:
            evict_count = self._cache_max_size // 4
            sorted_keys = sorted(
                self._query_cache.keys(),
                key=lambda k: self._query_cache[k][1],  # 按 timestamp 排序
            )
            for k in sorted_keys[:evict_count]:
                del self._query_cache[k]

    def invalidate_cache(self) -> None:
        """清空全部缓存（文档变更时调用）。"""
        self._query_cache.clear()

    # ── 索引 ──────────────────────────────────────────────

    async def index_text(self, text: str, metadata: dict[str, Any] | None = None,
                         chunk_size: int | None = None, chunk_overlap: int | None = None) -> int:
        """索引纯文本。返回分块数。chunk_size/chunk_overlap 未指定时用全局默认。"""
        await self._ensure_loaded()
        doc = Document(page_content=text, metadata=metadata or {})
        chunks = _splitter_for(chunk_size, chunk_overlap).split_documents([doc])
        if chunks:
            await self.retriever.add(chunks)
            self.invalidate_cache()
        return len(chunks)

    async def index_file(self, filepath: str, chunk_size: int | None = None,
                         chunk_overlap: int | None = None) -> int:
        """索引文件 —— 自动加载并分块。chunk_size/chunk_overlap 未指定时用全局默认。"""
        await self._ensure_loaded()
        doc = load_document(filepath)
        chunks = _splitter_for(chunk_size, chunk_overlap).split_documents([doc])
        if chunks:
            await self.retriever.add(chunks)
            self.invalidate_cache()
        return len(chunks)

    async def index_document_text(self, text: str, filename: str = "text",
                                  chunk_size: int | None = None,
                                  chunk_overlap: int | None = None) -> int:
        """索引文档文本（API 上传的文本内容）。无进度回调，一次性索引。"""
        return await self.index_document_text_with_progress(
            text, filename=filename, chunk_size=chunk_size, chunk_overlap=chunk_overlap,
        )

    async def index_document_text_with_progress(
        self, text: str, filename: str = "text",
        chunk_size: int | None = None, chunk_overlap: int | None = None,
        progress_cb: Callable[
            [int, int, list[Document], list[list[float]]], Awaitable[None]
        ] | None = None,
        doc_id: str | None = None,
        db: AsyncSession | None = None,
        user_id: uuid.UUID | None = None,
    ) -> int:
        """索引文档文本并逐步回调嵌入进度（幂等重索引）。

        与 index_document_text 行为一致：先清理同名旧 chunks → 切块 → 嵌入 → 进内存。
        嵌入按 ≤20 块分批，每批完成后回调 progress_cb，调用方负责在回调中
        将 batch_chunks + batch_vectors 落库 document_chunks 并更新进度。

        Args:
            text: 文档提取文本。
            filename: 文件名（RAG source 标识）。
            chunk_size: 切块大小，None 用全局默认。
            chunk_overlap: 重叠字符数，None 用全局默认。
            progress_cb: async (total, indexed, batch_chunks, batch_vectors) 进度回调；
                切块完成后先回调 (total, 0, [], []) 告知总数，之后每批嵌入完成
                回调累计已嵌入数。None 时不回调（仅进内存）。
            doc_id: 文档 DB UUID（字符串）；传入时切片 id 用它作前缀，与懒加载
                重建约定一致，保证 Qdrant payload 重建的 id 与 BM25 对齐。
            db: 数据库会话（记账用）——OpenAI embedder 每批把 usage 落本会话
                token_usage；None 表示不记账（保持可独立测试）。
            user_id: 归属用户 UUID（随 db 传入时生效）。

        Returns:
            分块总数。
        """
        await self._ensure_loaded()
        # 先清理该文档的内存 chunks：有 doc_id 按唯一键删（documents 路径），
        # 否则按 source 删（RAG 调试端点）
        if doc_id:
            await self.delete_document_by_doc_id(doc_id)
        else:
            await self.delete_document(filename)

        doc = Document(
            page_content=text,
            metadata={
                "source": filename,
                "format": filename.split(".")[-1],
                "doc_id": doc_id or "",
            },
        )
        if doc_id:
            doc.id = doc_id
        chunks = _splitter_for(chunk_size, chunk_overlap).split_documents([doc])
        if progress_cb is not None:
            await progress_cb(len(chunks), 0, [], [])
        for i in range(0, len(chunks), _INDEX_BATCH):
            batch = chunks[i:i + _INDEX_BATCH]
            vectors = await self._embedder.embed(
                [c.page_content for c in batch], db=db, user_id=user_id
            )
            if progress_cb is not None:
                await progress_cb(len(chunks), min(i + _INDEX_BATCH, len(chunks)), batch, vectors)
            await self.retriever.add(batch, vectors)
        self.invalidate_cache()
        return len(chunks)

    # ── 增量更新 ──────────────────────────────────────────

    async def update_document(self, text: str, doc_id: str,
                              chunk_size: int | None = None,
                              chunk_overlap: int | None = None) -> int:
        """更新文档 —— 删除旧 chunks → 重新分块 → 添加新 chunks。

        等价于幂等重索引，doc_id 为文档标识（通常是文件名）。

        Args:
            text: 新的文档内容
            doc_id: 文档标识（source）
            chunk_size: 切块大小，None 用全局默认
            chunk_overlap: 重叠字符数，None 用全局默认

        Returns:
            新分块数
        """
        removed = await self.delete_document(doc_id)
        if removed:
            logger.info("update_document: removed %d old chunks for '%s'", removed, doc_id)

        return await self.index_document_text(text, doc_id, chunk_size, chunk_overlap)

    async def delete_document(self, doc_id: str) -> int:
        """删除文档 —— 从 BM25 和向量库中删除该文档的所有 chunks（按 source 匹配，RAG 调试端点用）。

        Args:
            doc_id: 文档标识（匹配 metadata.source）

        Returns:
            删除的 chunk 数量
        """
        removed = await self.retriever.remove_by_source(doc_id)
        if removed:
            self.invalidate_cache()
            logger.info("delete_document: removed %d chunks for '%s'", removed, doc_id)
        return removed

    async def delete_document_by_doc_id(self, doc_id: str) -> int:
        """按 doc_id 删除文档索引（documents 路径的唯一键），防同名文件互相误删。"""
        removed = await self.retriever.remove_by_doc_id(doc_id)
        if removed:
            self.invalidate_cache()
            logger.info("delete_document_by_doc_id: removed %d chunks for '%s'", removed, doc_id)
        return removed

    # ── 查询 ──────────────────────────────────────────────

    async def search(self, query: str, top_k: int = 5, use_rerank: bool = True,
                     sources: set[str] | None = None) -> list[dict[str, Any]]:
        """混合检索 —— 返回最相关文档分块。支持缓存。

        Args:
            query: 检索问题。
            top_k: 返回结果数。
            use_rerank: 是否启用 MMR 重排序。
            sources: 限定检索的 source 集合（如集合内文档文件名）；None=检索全量。

        Returns:
            命中的文档分块列表。
        """
        await self._ensure_loaded()

        # 检查缓存（集合过滤结果不缓存，避免污染）
        if not use_rerank and sources is None:
            cached = self._cache_get(query, top_k, sources)
            if cached is not None:
                return cached

        # 检索后重排序（默认启用 MMR）；集合过滤在重排序前，只对集合内文档重排。
        # filter_payload 让 Qdrant 向量检索按 source 预过滤（BM25 由下方后置过滤兜底）。
        candidates = await self.retriever.search(
            query,
            top_k=top_k * 2 if use_rerank else top_k,
            filter_payload={"source": list(sources)} if sources else None,
        )
        if sources is not None:
            candidates = [(doc, score) for doc, score in candidates
                          if doc.metadata.get("source") in sources]
        results = (
            await rerank_results(query, candidates, top_k)
            if use_rerank
            else candidates[:top_k]
        )
        output = [
            {
                "content": doc.page_content[:500],
                "source": doc.metadata.get("source", ""),
                "score": round(score, 4),
                "chunk_index": doc.metadata.get("chunk_index", 0),
                "doc_id": doc.metadata.get("doc_id", ""),
            }
            for doc, score in results
        ]

        # 缓存仅对标准检索结果有效：重排序或调用方指定 sources 时结果多变，跳过缓存
        if not use_rerank and sources is None:
            self._cache_set(query, top_k, sources, output)

        return output

    async def query(
        self, question: str, top_k: int = 5, sources: set[str] | None = None
    ) -> tuple[str, list[dict[str, Any]]]:
        """增强生成 —— 检索 + 重排序 + 生成。

        Args:
            question: 用户问题。
            top_k: 返回结果数。
            sources: 限定检索的 source 集合（如授权集合内文档文件名）；None=全量。

        Returns:
            (回答文本, 引用来源列表)
        """
        await self._ensure_loaded()

        # 1. 检索 + 重排序 —— query 不使用缓存（会经过 rerank + LLM）；
        # 白名单在重排序前过滤（filter_payload 让 Qdrant 预过滤，BM25 后置兜底，
        # 与 search 的 sources 语义一致；空集合时 payload 置 None、下方 python 过滤为空）
        candidates = await self.retriever.search(
            question,
            top_k=top_k * 2,
            filter_payload={"source": list(sources)} if sources else None,
        )
        if sources is not None:
            candidates = [(doc, score) for doc, score in candidates
                          if doc.metadata.get("source") in sources]
        results = await rerank_results(question, candidates, top_k)

        if not results:
            return "知识库中没有找到相关信息。", []

        # 2. 构建上下文（支持压缩）
        source_refs = []
        for _, (doc, score) in enumerate(results):
            source_refs.append({
                "content": doc.page_content[:300],
                "source": doc.metadata.get("source", "未知"),
                "score": round(score, 4),
            })

        context_parts = []
        for i, (doc, _) in enumerate(results):
            context_parts.append(f"[来源 {i+1}] {doc.page_content}")
        context = "\n\n---\n\n".join(context_parts)

        # 3. 增强生成
        gateway = get_gateway()
        response = await gateway.generate(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是一个基于知识的问答助手。请严格根据以下资料回答问题。"
                        "如果资料中没有相关信息，请明确说'资料中未提及'。"
                        "在回答末尾标注引用的来源编号。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"参考资料：\n\n{context}\n\n---\n\n问题：{question}",
                },
            ],
            temperature=0.3,
            max_tokens=1024,
        )

        return response.get("content", ""), source_refs

    # ── 管理 ──────────────────────────────────────────────

    def stats(self) -> dict[str, Any]:
        """获取 RAG 索引统计信息。

        Returns:
            dict: {chunks, bm25_docs, vec_docs} 三个计数。
        """
        return {
            "chunks": self.retriever.size,
            "bm25_docs": self.retriever.bm25.size,
            "vec_docs": self.retriever.vector_store.size,
        }

    async def clear(self) -> None:
        """清空全部索引数据（向量库 + BM25 + 查询缓存）。

        Qdrant 模式下删除重建 collection（异步），内存模式清内存。
        """
        await self.retriever.clear()
        self._query_cache.clear()


# 全局 RAG 管道实例
_rag: RAGPipeline | None = None


def get_rag() -> RAGPipeline:
    """获取 RAGPipeline 全局单例（惰性初始化）。

    Returns:
        RAGPipeline: 全局唯一的 RAG 管道实例。
    """
    global _rag
    if _rag is None:
        _rag = RAGPipeline()
    return _rag
