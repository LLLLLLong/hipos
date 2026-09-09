"""检索后重排序 —— MMR (Maximal Marginal Relevance) 去重保留多样性。"""

import math

from src.rag.loader import Document


def mmr_rerank(
    query: str,
    candidates: list[tuple[Document, float]],
    top_k: int = 5,
    diversity_lambda: float = 0.3,
) -> list[tuple[Document, float]]:
    """MMR 重排序 —— 平衡相关性与多样性。

    Args:
        query: 查询文本
        candidates: [(doc, similarity_score), ...]
        top_k: 返回前 k 个结果
        diversity_lambda: 0=全部多样性, 1=全部相关性
    """
    if len(candidates) <= top_k:
        return candidates

    # 余弦相似度（简单的词袋模型）
    def _sim(a: str, b: str) -> float:
        """计算两个文本的余弦相似度（基于词袋模型）。

        Args:
            a: 第一个文本。
            b: 第二个文本。

        Returns:
            0.0 到 1.0 之间的相似度分数。
        """
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        intersection = words_a & words_b
        return len(intersection) / math.sqrt(len(words_a) * len(words_b))

    selected: list[tuple[Document, float]] = []
    remaining = list(candidates)

    # 第一个选最高分的
    remaining.sort(key=lambda x: x[1], reverse=True)
    best = remaining.pop(0)
    selected.append(best)

    while len(selected) < min(top_k, len(candidates)):
        mmr_scores = []
        for i, (doc, orig_score) in enumerate(remaining):
            relevance = orig_score
            max_sim = max(_sim(doc.page_content, s[0].page_content) for s in selected)
            mmr = diversity_lambda * relevance - (1 - diversity_lambda) * max_sim
            mmr_scores.append((i, mmr))

        mmr_scores.sort(key=lambda x: x[1], reverse=True)
        best_idx = mmr_scores[0][0]
        selected.append(remaining.pop(best_idx))

    return selected


async def rerank(
    query: str,
    candidates: list[tuple[Document, float]],
    top_k: int = 5,
    method: str = "mmr",
) -> list[tuple[Document, float]]:
    """统一重排序入口。"""
    return mmr_rerank(query, candidates, top_k)
