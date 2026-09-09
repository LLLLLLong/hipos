"""向量化接口 —— 统一 Embedder 抽象，支持多种 Embedding 模型。

支持：
- OpenAI 兼容 API（DeepSeek/OpenAI/自定义 endpoint）—— httpx 直连
- LocalEmbedder：本地 n-gram hash 兜底（无需 API，不计费）
每批最多 20 条，自动分批处理。
OpenAI 路径每批成功后把 usage 记入 token_usage（embed 调用方持有 db 时传入；
无 db 跳过记账，保持 embedder 可独立测试）。
"""

import math
import uuid
from abc import ABC, abstractmethod
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import settings
from src.core.token_tracker import log_usage


class Embedder(ABC):
    """向量化基类。"""

    dimension: int = 1024  # 默认向量维度（子类覆盖）

    @abstractmethod
    async def embed(
        self,
        texts: list[str],
        *,
        db: AsyncSession | None = None,
        user_id: uuid.UUID | None = None,
    ) -> list[list[float]]:
        """将文本列表向量化。

        Args:
            texts: 待向量化的文本列表。
            db: 可选数据库会话——OpenAI 路径把 usage 落 token_usage；无 db 跳过记账。
            user_id: 可选归属用户。
        """

    async def embed_query(
        self,
        text: str,
        *,
        db: AsyncSession | None = None,
        user_id: uuid.UUID | None = None,
    ) -> list[float]:
        """将查询文本向量化（单文本快捷方式）。"""
        results = await self.embed([text], db=db, user_id=user_id)
        return results[0]

    def cosine_similarity(self, a: list[float], b: list[float]) -> float:
        """余弦相似度。"""
        dot = sum(x * y for x, y in zip(a, b, strict=False))
        norm_a = math.sqrt(sum(x * x for x in a))
        norm_b = math.sqrt(sum(x * x for x in b))
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)


class OpenAIEmbedder(Embedder):
    """OpenAI 兼容 Embedding —— 使用 httpx 直连 /v1/embeddings API。

    仅支持 OpenAI 兼容 endpoint（DeepSeek 不提供 embedding 接口）。
    从 settings 读取 api_key 和 base_url。
    """

    dimension: int = 1536
    batch_size: int = 20

    def __init__(
        self,
        api_key: str = "",
        base_url: str = "",
        model: str = "",
    ):
        """初始化 OpenAI 兼容 Embedder。

        Args:
            api_key: API 密钥，为空则从 settings 自动解析（仅 OpenAI）。
            base_url: API 基础地址，为空则从 settings 自动解析。
            model: Embedding 模型名，为空则取 settings.embedding_model 或默认值。
        """
        # 从 settings 自动解析 api_key 和 base_url
        self.api_key = api_key or _resolve_api_key()
        self.base_url = base_url or _resolve_base_url()
        self.model = model or settings.embedding_model or "text-embedding-3-small"
        self._http: httpx.AsyncClient | None = None

    async def _client(self) -> httpx.AsyncClient:
        """获取或创建持久化的 httpx 客户端（懒加载）。

        Returns:
            已配置认证头和超时的 AsyncClient 实例。
        """
        if self._http is None:
            self._http = httpx.AsyncClient(
                timeout=30,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
            )
        return self._http

    async def embed(
        self,
        texts: list[str],
        *,
        db: AsyncSession | None = None,
        user_id: uuid.UUID | None = None,
    ) -> list[list[float]]:
        """批量向量化 —— 自动分批处理；每批成功后把 usage 落 token_usage（无 db 不记）。"""
        all_embeddings: list[list[float]] = []
        client = await self._client()
        url = f"{self.base_url.rstrip('/')}/embeddings"

        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            resp = await client.post(
                url,
                json={
                    "model": self.model,
                    "input": batch,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            for item in data["data"]:
                all_embeddings.append(item["embedding"])
            if db is not None:
                await self._log_batch_usage(db, user_id, batch, data)

        # 从实际返回结果自动检测维度
        if all_embeddings and self.dimension != len(all_embeddings[0]):
            self.dimension = len(all_embeddings[0])

        return all_embeddings

    async def _log_batch_usage(
        self,
        db: AsyncSession,
        user_id: uuid.UUID | None,
        batch: list[str],
        data: dict[str, Any],
    ) -> None:
        """把单批 embedding 的 usage 写入 token_usage（endpoint=/embed）。

        OpenAI 兼容 /embeddings 响应含 usage.total_tokens/prompt_tokens；缺失时按
        输入字符约 4 字符 1 token 兜底估算（与网关出口 estimate_tokens 口径一致）。
        embedding 无 LLM 价口径——显式传 cost=0.0 短路计价（与未知模型记 0
        语义一致，token 数仍落库供按模型统计）。
        """
        usage = data.get("usage") or {}
        tokens = usage.get("total_tokens") or usage.get("prompt_tokens") or 0
        if not tokens:
            tokens = max(1, sum(len(t) for t in batch) // 4)
        await log_usage(
            db,
            user_id=user_id,
            model=self.model,
            endpoint="/embed",
            prompt_tokens=tokens,
            completion_tokens=0,
            total_tokens=tokens,
            cost=0.0,
        )

    async def close(self) -> None:
        """关闭底层的 httpx 客户端连接。"""
        if self._http:
            await self._http.aclose()
            self._http = None


class LocalEmbedder(Embedder):
    """本地简单向量化 —— 基于字符 n-gram hash，无需外部 API。

    用于开发和测试阶段，不依赖外部 embedding 服务。
    当没有 API Key 时自动作为 fallback。本地计算无外部调用，不计费。
    """

    dimension: int = 256

    async def embed(
        self,
        texts: list[str],
        *,
        db: AsyncSession | None = None,
        user_id: uuid.UUID | None = None,
    ) -> list[list[float]]:
        """使用 n-gram hash 将文本批量向量化（无需外部 API）。

        Args:
            texts: 待向量化的文本列表。
            db: 仅签名兼容（本地路径无外部调用，不记账）。
            user_id: 仅签名兼容。

        Returns:
            向量列表，每个向量为 dimension 维的浮点数列表。
        """
        return [_ngram_hash(text, self.dimension) for text in texts]


def _ngram_hash(text: str, dim: int) -> list[float]:
    """n-gram 哈希向量化 —— 轻量、确定性、离线可用。"""
    vec = [0.0] * dim
    text = text.lower()
    for n in (2, 3, 4):
        for i in range(len(text) - n + 1):
            h = abs(hash(text[i : i + n])) % dim
            vec[h] += 1.0
    # L2 归一化
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def _resolve_api_key() -> str:
    """解析 embedding API Key —— 仅 OpenAI（DeepSeek 不支持 embedding）。"""
    if settings.openai_api_key:
        return settings.openai_api_key
    return ""


def _resolve_base_url() -> str:
    """解析 embedding Base URL —— 仅 OpenAI。"""
    if settings.openai_api_key and settings.openai_base_url:
        return settings.openai_base_url.rstrip("/")
    return "https://api.openai.com/v1"


def get_embedder() -> Embedder:
    """工厂函数：自动选择 Embedder。

    有 API Key 且不为空 → OpenAIEmbedder（httpx 直连）
    无 API Key → LocalEmbedder（n-gram hash 兜底）
    """
    api_key = _resolve_api_key()
    if api_key:
        return OpenAIEmbedder(api_key=api_key, base_url=_resolve_base_url())
    return LocalEmbedder()
