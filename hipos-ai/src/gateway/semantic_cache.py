"""语义缓存 —— 精确哈希缓存：user + model + messages 命中复用。

策略：
1. 精确哈希：user_id + model + 完整 messages 哈希一致 → 直接返回
2. 按用户隔离：缓存键含 user_id，用户 A 的回复不会被用户 B 命中
3. LRU 淘汰：超过 max_size 时淘汰最旧条目。
4. 推理模型跳过：只缓存正文，命中会丢思考块 → reasoner 等一律直连模型（见 _is_reasoning_model）。
"""

import hashlib
import json
import time
from collections import OrderedDict
from typing import Any, TypedDict


class _Entry(TypedDict):
    """缓存条目：写入时间戳 + 响应内容。"""

    ts: float
    response: str


# 推理模型（deepseek-v4 系 / o1/o3/o4 系列）的响应含思考过程，
# 而本缓存只存正文 —— 缓存命中会丢思考块（推理模型首答后重复同问只见正文不见推理）。
# 这类模型一律不缓存：get 短路 miss（防命中旧条目），set 拒绝写入（防新建仅正文条目）。
# 与网关直连的推理族对齐；判定须与 chat_service._is_reasoner_model 同步。
def _is_reasoning_model(model: str) -> bool:
    m = model.lower()
    return (
        "reasoner" in m
        or "deepseek-v4" in m
        or m.startswith(("o1", "o3", "o4"))
    )


class SemanticCache:
    """LLM 响应缓存 —— 减少重复调用，节省成本。"""

    max_size: int = 256
    ttl_seconds: int = 300  # 5 分钟过期

    def __init__(self, max_size: int = 256, ttl_seconds: int = 300):
        """初始化语义缓存。

        Args:
            max_size: 最大缓存条目数，超出时 LRU 淘汰最旧条目。
            ttl_seconds: 缓存条目的有效期（秒），过期自动失效。
        """
        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self._store: OrderedDict[str, _Entry] = OrderedDict()

    def _key(self, user_id: str, messages: list[dict[str, Any]], model: str) -> str:
        """生成缓存键：user_id + model + 完整 messages 序列的确定性哈希。

        同一用户的相同请求才命中；不同用户的相同 prompt 哈希不同，
        防止用户 A 的机密内容在 TTL 内被用户 B 命中复用。
        """
        raw = (
            f"{user_id}|{model}|"
            f"{json.dumps(messages, ensure_ascii=False, sort_keys=True)}"
        )
        return hashlib.sha256(raw.encode()).hexdigest()

    def get(self, user_id: str, messages: list[dict[str, Any]], model: str) -> str | None:
        """查找缓存（推理模型恒 miss：缓存仅存正文，命中会丢思考块）。"""
        if _is_reasoning_model(model):
            return None
        key = self._key(user_id, messages, model)
        entry = self._store.get(key)
        if entry is None:
            return None
        if time.time() - entry["ts"] > self.ttl_seconds:
            del self._store[key]
            return None
        # 移到末尾（最近使用）
        self._store.move_to_end(key)
        return entry["response"]

    def set(
        self, user_id: str, messages: list[dict[str, Any]], model: str, response: str
    ) -> None:
        """写入缓存（推理模型拒绝写入，见 _is_reasoning_model）。"""
        if _is_reasoning_model(model):
            return
        key = self._key(user_id, messages, model)
        if key in self._store:
            self._store.move_to_end(key)
        else:
            if len(self._store) >= self.max_size:
                self._store.popitem(last=False)  # 淘汰最旧
            self._store[key] = {"ts": time.time(), "response": response}

    def stats(self) -> dict[str, int]:
        """缓存统计。"""
        now = time.time()
        valid = sum(
            1 for v in self._store.values() if now - v["ts"] <= self.ttl_seconds
        )
        return {
            "size": len(self._store),
            "valid": valid,
            "expired": len(self._store) - valid,
            "max_size": self.max_size,
            "ttl_seconds": self.ttl_seconds,
        }


# 全局缓存实例
cache = SemanticCache()
