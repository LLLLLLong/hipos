"""混合检索器 —— BM25 关键词检索 + 向量语义检索 + 加权融合。

VectorStore：内存向量存储 + 余弦相似度搜索
BM25Retriever：经典 TF-IDF 变体关键词检索
HybridRetriever：BM25 和向量检索结果加权合并

索引与向量持久化到 document_chunks（embedding 列真相）；向量索引可选
Qdrant（settings.rag_use_qdrant）：启用且连接成功时检索走 Qdrant，否则降级内存
VectorStore。BM25 始终从 document_chunks 正文重建（统一来源）。
"""

import logging
import math
import uuid
from collections import Counter
from typing import Any, cast

from src.core.config import settings

from .embedder import Embedder, LocalEmbedder
from .loader import Document

logger = logging.getLogger(__name__)

try:
    from .vector_store_qdrant import QdrantVectorStore
except ImportError:  # qdrant-client 未安装时禁用 Qdrant
    QdrantVectorStore = None  # type: ignore[assignment, misc]  # 未安装时置 None，构造期探测降级内存索引


def _document_from_payload(payload: dict[str, Any]) -> Document:
    """从 Qdrant payload 重建 Document —— id 取写入时的 _id，与 BM25 侧对齐。"""
    return Document(
        page_content=payload.get("content", ""),
        metadata={
            "source": payload.get("source", ""),
            "chunk_index": payload.get("chunk_index", 0),
            "doc_id": payload.get("doc_id", ""),
        },
        id=payload.get("_id", ""),
    )


class VectorStore:
    """内存向量存储 —— 余弦相似度搜索。"""

    def __init__(self, embedder: Embedder | None = None):
        """初始化内存向量存储。

        Args:
            embedder: 文本嵌入器，默认使用 LocalEmbedder。
        """
        self.embedder = embedder or LocalEmbedder()
        self._documents: list[Document] = []
        self._vectors: list[list[float]] = []

    async def add(
        self, documents: list[Document], vectors: list[list[float]] | None = None
    ) -> None:
        """添加文档并向量化。vectors 为空时自行嵌入，非空时直接使用预嵌入向量。"""
        if vectors is None:
            vectors = await self.embedder.embed([doc.page_content for doc in documents])
        self._documents.extend(documents)
        self._vectors.extend(vectors)

    def clear(self) -> None:
        """清空所有文档和向量索引。

        Returns:
            None
        """
        self._documents.clear()
        self._vectors.clear()

    def remove_by_source(self, source: str) -> int:
        """删除指定 source 的所有文档。返回删除数量。"""
        removed = 0
        keep_docs: list[Document] = []
        keep_vecs: list[list[float]] = []
        for doc, vec in zip(self._documents, self._vectors, strict=False):
            if doc.metadata.get("source") == source:
                removed += 1
            else:
                keep_docs.append(doc)
                keep_vecs.append(vec)
        self._documents = keep_docs
        self._vectors = keep_vecs
        return removed

    def remove_by_doc_id(self, doc_id: str) -> int:
        """删除指定 doc_id 的所有文档（documents 路径唯一键）。返回删除数量。"""
        removed = 0
        keep_docs: list[Document] = []
        keep_vecs: list[list[float]] = []
        for doc, vec in zip(self._documents, self._vectors, strict=False):
            if doc.metadata.get("doc_id") == doc_id:
                removed += 1
            else:
                keep_docs.append(doc)
                keep_vecs.append(vec)
        self._documents = keep_docs
        self._vectors = keep_vecs
        return removed

    @property
    def size(self) -> int:
        """已索引的文档数量。

        Returns:
            int: 已存储的文档总数。
        """
        return len(self._documents)

    @property
    def documents(self) -> list[Document]:
        """暴露文档列表 —— 用于 BM25 索引重建。"""
        return list(self._documents)

    async def search(self, query: str, top_k: int = 5) -> list[tuple[Document, float]]:
        """向量语义搜索。"""
        if not self._vectors:
            return []

        query_vec = await self.embedder.embed_query(query)

        scores = []
        for i, doc_vec in enumerate(self._vectors):
            sim = self.embedder.cosine_similarity(query_vec, doc_vec)
            scores.append((self._documents[i], sim))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


class BM25Retriever:
    """BM25 关键词检索 —— 基于 TF-IDF 的经典算法。

    k1=1.5: term saturation（默认值）
    b=0.75: 文档长度归一化
    """

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        """初始化 BM25 检索器。

        Args:
            k1: 词频饱和度参数，默认 1.5。
            b: 文档长度归一化参数，默认 0.75。
        """
        self.k1 = k1
        self.b = b
        self._documents: list[Document] = []
        self._doc_len: list[int] = []
        self._avgdl: float = 0.0
        self._idf: dict[str, float] = {}
        self._df: Counter[str] = Counter()  # 文档频率
        self._tf: list[Counter[str]] = []    # 每个文档的词频

    def add(self, documents: list[Document]) -> None:
        """添加文档并重建索引。"""
        for doc in documents:
            words = _tokenize(doc.page_content)
            tf = Counter(words)
            self._documents.append(doc)
            self._doc_len.append(len(words))
            self._tf.append(tf)
            for w in set(words):
                self._df[w] += 1

        total = len(self._documents)
        self._avgdl = sum(self._doc_len) / max(total, 1)
        self._idf = {
            w: math.log(1 + (total - f + 0.5) / (f + 0.5))
            for w, f in self._df.items()
        }

    def remove_by_source(self, source: str) -> int:
        """删除指定 source 的所有文档，并重建索引。返回删除数量。"""
        removed = 0
        keep_indices = []
        for i, doc in enumerate(self._documents):
            if doc.metadata.get("source") == source:
                removed += 1
            else:
                keep_indices.append(i)

        if removed == 0:
            return 0

        # 保留未删除的文档并重建索引
        self._prune_indices(keep_indices)
        return removed

    def _prune_indices(self, keep_indices: list[int]) -> None:
        """按保留下标重建索引 —— remove_by_source/remove_by_doc_id 共用。"""
        self._documents = [self._documents[i] for i in keep_indices]
        self._tf = [self._tf[i] for i in keep_indices]
        self._doc_len = [self._doc_len[i] for i in keep_indices]

        # 重建 DF 和 IDF
        self._df = Counter()
        for tf in self._tf:
            for w in tf:
                self._df[w] += 1

        total = len(self._documents)
        self._avgdl = sum(self._doc_len) / max(total, 1)
        self._idf = {
            w: math.log(1 + (total - f + 0.5) / (f + 0.5))
            for w, f in self._df.items()
        }

    def remove_by_doc_id(self, doc_id: str) -> int:
        """删除指定 doc_id 的所有文档（documents 路径唯一键），并重建索引。返回删除数量。"""
        keep_indices = [i for i, doc in enumerate(self._documents)
                        if doc.metadata.get("doc_id") != doc_id]
        removed = len(self._documents) - len(keep_indices)
        if removed:
            self._prune_indices(keep_indices)
        return removed

    def clear(self) -> None:
        """清空 BM25 索引 —— 重置所有文档、词频和 IDF 统计。

        Returns:
            None
        """
        self._documents.clear()
        self._doc_len.clear()
        self._df.clear()
        self._tf.clear()
        self._idf.clear()

    @property
    def size(self) -> int:
        """BM25 索引中的文档数量。

        Returns:
            int: 已索引的文档总数。
        """
        return len(self._documents)

    def search(self, query: str, top_k: int = 5) -> list[tuple[Document, float]]:
        """BM25 关键词搜索。"""
        if not self._documents:
            return []

        query_words = _tokenize(query)
        scores = []
        for i, doc_tf in enumerate(self._tf):
            score = 0.0
            for w in query_words:
                if w not in self._idf:
                    continue
                tf = doc_tf.get(w, 0)
                idf = self._idf[w]
                dl = self._doc_len[i]
                numerator = tf * (self.k1 + 1)
                denominator = tf + self.k1 * (1 - self.b + self.b * dl / self._avgdl)
                score += idf * numerator / max(denominator, 0.001)
            scores.append((self._documents[i], score))

        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:top_k]


class HybridRetriever:
    """混合检索器 —— BM25 + 向量检索加权融合。

    权重 alpha: 0=纯 BM25, 1=纯向量。向量索引可选 Qdrant（启用且可用时），
    否则内存 VectorStore；BM25 始终在内存维护（正文来源 document_chunks）。
    """

    def __init__(self, embedder: Embedder | None = None, alpha: float = 0.5):
        """初始化混合检索器。

        Args:
            embedder: 文本嵌入器，默认使用 LocalEmbedder。
            alpha: 融合权重，0=纯 BM25，1=纯向量，默认 0.5。
        """
        self.alpha = alpha
        self._embedder = embedder or LocalEmbedder()
        self.bm25 = BM25Retriever()
        self._qdrant = False
        if settings.rag_use_qdrant and QdrantVectorStore is not None:
            try:
                self.vector_store: VectorStore | QdrantVectorStore = QdrantVectorStore(
                    url=settings.qdrant_url,
                    collection_name=settings.qdrant_collection,
                    embedder=self._embedder,
                    dimension=self._embedder.dimension,
                )
                self._qdrant = True
                logger.info(
                    "Qdrant 向量索引已启用: %s/%s",
                    settings.qdrant_url, settings.qdrant_collection,
                )
            except Exception as exc:
                self.vector_store = VectorStore(self._embedder)
                logger.warning("Qdrant 不可用，降级内存向量索引: %s", exc)
        else:
            self.vector_store = VectorStore(self._embedder)

    @property
    def uses_qdrant(self) -> bool:
        """向量索引当前是否走 Qdrant（启用且构造期连接成功）。"""
        return self._qdrant

    async def restore_from_db(
        self, docs: list[Document], vectors: list[list[float]],
    ) -> None:
        """重启后从 document_chunks 恢复索引。

        BM25 始终从正文重建；向量：Qdrant 持久化无需恢复（仅同步计数），
        内存模式从 embedding 列恢复。由 pipeline 懒加载调用。
        """
        self.bm25.clear()
        self.bm25.add(docs)
        if self._qdrant:
            await cast("QdrantVectorStore", self.vector_store).count()
        else:
            self.vector_store.clear()
            await cast("VectorStore", self.vector_store).add(docs, vectors)

    async def add(
        self, documents: list[Document], vectors: list[list[float]] | None = None,
    ) -> None:
        """双写：向量写 self.vector_store（Qdrant 或内存）+ BM25 始终写。

        Args:
            documents: 待添加的文档列表。
            vectors: 预嵌入向量（与 documents 一一对应），None 时自行嵌入。
        """
        if self._qdrant:
            if vectors is None:
                vectors = await self._embedder.embed(
                    [d.page_content for d in documents],
                )
            await cast("QdrantVectorStore", self.vector_store).add(
                ids=[str(uuid.uuid4()) for _ in documents],
                vectors=vectors,
                payloads=[{
                    "_id": d.id,
                    "source": d.metadata.get("source", ""),
                    "chunk_index": d.metadata.get("chunk_index", 0),
                    "doc_id": d.metadata.get("doc_id", ""),
                    "content": d.page_content,
                } for d in documents],
            )
        else:
            await cast("VectorStore", self.vector_store).add(documents, vectors)
        self.bm25.add(documents)

    async def remove_by_source(self, source: str) -> int:
        """删除指定 source 的所有文档。返回删除数量。"""
        if self._qdrant:
            qd = cast("QdrantVectorStore", self.vector_store)
            vec_removed = await qd.delete_by_source(source)
        else:
            vec_removed = cast("VectorStore", self.vector_store).remove_by_source(source)
        bm_removed = self.bm25.remove_by_source(source)
        return max(vec_removed, bm_removed)

    async def remove_by_doc_id(self, doc_id: str) -> int:
        """按 doc_id 删除所有文档（documents 路径唯一键）。返回删除数量。"""
        if self._qdrant:
            qd = cast("QdrantVectorStore", self.vector_store)
            vec_removed = await qd.delete_by_doc_id(doc_id)
        else:
            vec_removed = cast("VectorStore", self.vector_store).remove_by_doc_id(doc_id)
        bm_removed = self.bm25.remove_by_doc_id(doc_id)
        return max(vec_removed, bm_removed)

    async def clear(self) -> None:
        """清空向量索引（Qdrant 删除重建 collection）+ BM25。"""
        if self._qdrant:
            await cast("QdrantVectorStore", self.vector_store).clear()
        else:
            self.vector_store.clear()
        self.bm25.clear()

    @property
    def size(self) -> int:
        """混合检索器中的文档数量（以向量库数量为准）。

        Returns:
            int: 已索引的文档总数。
        """
        return self.vector_store.size

    async def search(
        self,
        query: str,
        top_k: int = 5,
        alpha: float | None = None,
        filter_payload: dict[str, Any] | None = None,
    ) -> list[tuple[Document, float]]:
        """混合搜索 —— 加权融合 BM25 和向量分数。

        filter_payload: Qdrant 模式下向量检索的 payload 过滤（如 {"source": [...]}），
            内存模式忽略（由调用方统一后置过滤）。
        """
        alpha = alpha if alpha is not None else self.alpha

        # 并行执行两种检索
        bm25_results = self.bm25.search(query, top_k * 2)
        if self._qdrant:
            query_vec = await self._embedder.embed_query(query)
            qd_hits = await cast("QdrantVectorStore", self.vector_store).search(
                query_vec, top_k * 2, filter_payload,
            )
            vector_results = [
                (_document_from_payload(payload), score)
                for _, payload, score in qd_hits
            ]
        else:
            vector_results = await cast("VectorStore", self.vector_store).search(
                query, top_k * 2,
            )

        # 归一化并融合
        bm25_map = {doc.id: (doc, score) for doc, score in bm25_results}
        vec_map = {doc.id: (doc, score) for doc, score in vector_results}

        all_ids = set(bm25_map) | set(vec_map)
        fused = []
        for doc_id in all_ids:
            bm_doc, bm_score = bm25_map.get(doc_id, (None, 0.0))
            v_doc, v_score = vec_map.get(doc_id, (None, 0.0))
            doc = bm_doc or v_doc
            if doc:
                # BM25 词频计数与向量相似度量级不同，融合前各自 min-max 归一到 [0, 1]，
                # 避免一路分数压过另一路
                fused_score = (
                    (1 - alpha) * _norm(bm_score, bm25_results)
                    + alpha * _norm(v_score, vector_results)
                )
                fused.append((doc, fused_score))

        fused.sort(key=lambda x: x[1], reverse=True)
        return fused[:top_k]


def _tokenize(text: str) -> list[str]:
    """中文 + 英文混合分词。"""
    import re
    # 英文字母数字 + 中文单个字
    tokens = []
    for word in re.findall(r'[a-zA-Z0-9]+|[^\x00-\x7F]', text):
        if ord(word[0]) > 127:
            # 中文逐字切分
            tokens.extend(word)
        else:
            tokens.append(word.lower())
    return tokens


def _norm(score: float, results: list[tuple[Document, float]]) -> float:
    """min-max 归一化。"""
    scores = [s for _, s in results] if results else [0]
    min_s = min(scores)
    max_s = max(scores)
    if max_s == min_s:
        return 0.5
    return (score - min_s) / (max_s - min_s)
