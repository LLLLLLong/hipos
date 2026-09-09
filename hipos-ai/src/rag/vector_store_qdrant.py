"""Qdrant 持久化向量索引（可选）—— 只负责向量检索。

启用（settings.rag_use_qdrant）后作为 HybridRetriever 的向量索引：
切片正文真相仍在 document_chunks 表，Qdrant 仅存向量 + 检索用 payload。
构造期探测连通性并建 collection，失败抛异常，由 HybridRetriever 降级内存向量。
"""

import logging
from typing import Any

from qdrant_client import AsyncQdrantClient, QdrantClient, models

logger = logging.getLogger(__name__)


def _match_filter(payload_filter: dict[str, Any] | None) -> models.Filter | None:
    """payload 过滤条件 → Qdrant Filter。值可为标量（MatchValue）或列表（MatchAny）。"""
    if not payload_filter:
        return None
    must: list[models.FieldCondition] = []
    for key, value in payload_filter.items():
        if isinstance(value, (list, tuple, set)):
            if value:
                must.append(models.FieldCondition(
                    key=key, match=models.MatchAny(any=list(value)),
                ))
        else:
            must.append(models.FieldCondition(
                key=key, match=models.MatchValue(value=value),
            ))
    # qdrant Filter 接受 FieldCondition 联合
    return models.Filter(must=must) if must else None  # type: ignore[arg-type]


class QdrantVectorStore:
    """Qdrant 持久化向量索引。

    add 接收预嵌入向量（调用方 embedder 生成）；search 返回 (id, payload, score)。
    运行时单次失败只记日志不抛 —— 可选索引，失败不影响主链路（BM25 主索引）。
    """

    def __init__(
        self, url: str, collection_name: str, embedder: Any, dimension: int | None = None,
    ):
        """初始化 Qdrant 向量索引。

        Args:
            url: Qdrant 服务地址（REST，默认 6333）。
            collection_name: collection 名称。
            embedder: 文本嵌入器（dimension 未显式给时取其维度）。
            dimension: 向量维度，None 时取 embedder.dimension。
        """
        self.collection_name = collection_name
        self.dimension = dimension or embedder.dimension
        self._doc_count = 0
        # prefer_grpc=False：固定走 REST，避免 localhost 被自动切 gRPC(6334) 端口
        self._client = AsyncQdrantClient(url=url, prefer_grpc=False, timeout=5)
        # 构造期用同步 client 探测连通性 + 建 collection：失败抛异常由调用方降级
        sync = QdrantClient(url=url, prefer_grpc=False, timeout=5)
        try:
            if not sync.collection_exists(collection_name):
                sync.create_collection(
                    collection_name=collection_name,
                    vectors_config=models.VectorParams(
                        size=self.dimension, distance=models.Distance.COSINE,
                    ),
                )
                logger.info(
                    "Qdrant collection 已创建: %s (dim=%d)",
                    collection_name,
                    self.dimension,
                )
        finally:
            sync.close()

    async def add(
        self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]],
    ) -> None:
        """批量 upsert —— payload 含 source/chunk_index/doc_id/content，供过滤重建。"""
        if not ids:
            return
        if vectors and len(vectors[0]) != self.dimension:
            # embedder 维度变化时跳过 upsert（避免 collection 维度校验报错）
            logger.warning(
                "Qdrant 向量维度不匹配 (%d != %d)，跳过本批向量索引",
                len(vectors[0]), self.dimension,
            )
            return
        try:
            await self._client.upsert(
                collection_name=self.collection_name,
                points=[
                    models.PointStruct(id=i, vector=v, payload=p)
                    for i, v, p in zip(ids, vectors, payloads, strict=True)
                ],
            )
            self._doc_count += len(ids)
        except Exception as exc:
            logger.warning("Qdrant upsert 失败，本次跳过向量索引: %s", exc)

    async def search(
        self,
        query_vector: list[float],
        top_k: int,
        filter_payload: dict[str, Any] | None = None,
    ) -> list[tuple[str, dict[str, Any], float]]:
        """向量检索，可按 payload 过滤。返回 (id, payload, score) 列表。"""
        try:
            hits = await self._client.query_points(
                collection_name=self.collection_name,
                query=query_vector,
                limit=top_k,
                query_filter=_match_filter(filter_payload),
                with_payload=True,
            )
            return [
                (str(h.id), h.payload or {}, float(h.score or 0.0))
                for h in hits.points
            ]
        except Exception as exc:
            logger.warning("Qdrant search 失败，本次向量检索降级: %s", exc)
            return []

    async def delete_by_source(self, source: str) -> int:
        """按 source 过滤删除全部 points，返回删除数量。"""
        return await self._delete_by_payload({"source": source})

    async def delete_by_doc_id(self, doc_id: str) -> int:
        """按 doc_id 过滤删除全部 points（documents 路径唯一键），返回删除数量。"""
        return await self._delete_by_payload({"doc_id": doc_id})

    async def _delete_by_payload(self, payload_filter: dict[str, Any]) -> int:
        """按单键 payload 过滤删除全部 points，返回删除数量。"""
        qfilter = _match_filter(payload_filter)
        try:
            res = await self._client.count(
                collection_name=self.collection_name, count_filter=qfilter, exact=True,
            )
            deleted = int(res.count)
            await self._client.delete(
                collection_name=self.collection_name,
                # payload_filter 非空时 qfilter 必为 Filter
                points_selector=models.FilterSelector(filter=qfilter),  # type: ignore[arg-type]
            )
            self._doc_count = max(0, self._doc_count - deleted)
            return deleted
        except Exception as exc:
            logger.warning("Qdrant delete_by_payload 失败: %s", exc)
            return 0

    async def clear(self) -> None:
        """清空全部 points —— 删除后重建 collection。"""
        try:
            await self._client.delete_collection(self.collection_name)
            await self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=self.dimension, distance=models.Distance.COSINE,
                ),
            )
            self._doc_count = 0
        except Exception as exc:
            logger.warning("Qdrant clear 失败: %s", exc)

    async def count(self) -> int:
        """Qdrant 侧 point 总数，同时同步本地计数供 stats 使用。"""
        try:
            res = await self._client.count(
                collection_name=self.collection_name, exact=True,
            )
            self._doc_count = int(res.count)
        except Exception as exc:
            logger.warning("Qdrant count 失败: %s", exc)
        return self._doc_count

    @property
    def size(self) -> int:
        """已索引 point 数（进程内维护的计数，供同步 stats 使用）。"""
        return self._doc_count
