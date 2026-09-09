"""进站 webhook 消费去重 —— at-least-once：同键重复投递幂等返回、不二次触发流程。

对外只依赖两个动作：derive_delivery_key 算去重键，consume_webhook_once 去重消费一次。
executor 真实触发经 runner 注入（webhook_trigger_api 以 run_and_record 闭包传入），
便于单测隔离（runner 换伪函数验证去重语义而非真实执行流程）。
登记先于执行提交、执行完才回填：进程崩溃会留下未回填残留行，超 TTL 后按惰性 reclaim
重跑（见 _RECLAIM_TTL_SECONDS），防"事件已触发但结果永久丢失、同键重投被永远压制"。
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from src.crud.webhook_delivery_repository import WebhookDeliveryRepository
from src.models.webhook_delivery import WebhookDelivery
from src.models.workflow import Workflow

logger = logging.getLogger(__name__)

# 客户端幂等信号候选头（按序取首个非空）——与出站幂等的 Idempotency-Key 惯例同源
_IDEMPOTENCY_HEADERS = ("Idempotency-Key", "X-Event-Id", "X-Webhook-Id")
# 崩溃残留 reclaim TTL：登记在 runner 同步执行流程前提交、执行完才回填，进程崩溃/重启会
# 留下未回填登记行（response_payload=None）——否则同键重投永远拿到 processing 占位、事件
# 静默丢失。未回填且登记超本阈值视为崩溃残留，允许同键重投真正重跑（惰性 reclaim，无后台任务）。
# TTL 须 > 流程同步执行总时限上限（全局 300s 硬编码），避免把"仍在跑"误判为过期而双执行。
_RECLAIM_TTL_SECONDS = 600


def client_idempotency_key(headers: Mapping[str, str]) -> str | None:
    """取客户端幂等键头（首个非空、去空白）；无则回落请求体 hash。"""
    for name in _IDEMPOTENCY_HEADERS:
        value = headers.get(name)
        if value and value.strip():
            return value.strip()
    return None


def canonical_body_key(inputs: dict[str, Any]) -> str:
    """规范化请求体 hash：按真实执行入参排序键 JSON → sha256[:32]。

    语义等价的重复投递同键（字段序/空白不影响）；与 header 幂等键各自独立成键，
    互不串扰。
    """
    canonical = json.dumps(
        inputs, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def derive_delivery_key(
    headers: Mapping[str, str], inputs: dict[str, Any]
) -> tuple[str, str]:
    """推导进站去重键：优先级 client 幂等键 > 规范化请求体 hash。返回 (去重键, 来源)。"""
    client_key = client_idempotency_key(headers)
    if client_key is not None:
        hashed = hashlib.sha256(client_key.encode("utf-8")).hexdigest()[:32]
        return hashed, "header"
    return canonical_body_key(inputs), "body_hash"


def _processing_response(workflow_id: uuid.UUID) -> dict[str, Any]:
    """在途占位响应：登记已存在但未回填（并发重投/未过期崩溃残留），不二次触发。"""
    return {"workflow_id": str(workflow_id), "status": "processing"}


def _expired_residue(delivery: WebhookDelivery | None) -> bool:
    """崩溃残留是否已过 TTL：未回填且登记超阈值；已回填的成行记录永不过期（保持幂等）。"""
    if delivery is None or delivery.response_payload is not None:
        return False
    if delivery.created_at is None:
        return False  # 创建时间未落（未刷新读回），保守按在途处理不 reclaim
    # created_at 为 server func.now() 落库的 naive-UTC，与 UTC 时钟比较判龄
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    return (now_utc - delivery.created_at).total_seconds() > _RECLAIM_TTL_SECONDS


async def consume_webhook_once(
    db: AsyncSession,
    workflow: Workflow,
    dedup_key: str,
    key_source: str,
    runner: Callable[[], Awaitable[dict[str, Any]]],
) -> tuple[dict[str, Any], bool]:
    """at-least-once 去重消费一次进站事件，返回 (响应, 是否重放)。

    新键：reserve 先行提交登记（唯一索引从此对并发重投生效）→ 执行 runner 恰好一次
    触发 → 回填响应。已消费：不二次触发，幂等返回原触发响应；响应尚未回填且未过期
    （处理中/近期崩溃残留）返回占位不重跑。崩溃残留超 TTL 惰性 reclaim——删残留重登，
    允许同键重投真正重跑（竞态由唯一索引兜底，败者回落占位）。任何失败只记日志不抛出。
    """
    delivery, duplicate = await WebhookDeliveryRepository(db).reserve(
        workflow.id, dedup_key, key_source
    )
    if duplicate and not _expired_residue(delivery):
        # 未过期既有登记：已回填幂等返回；在途（未回填）返回占位，均不二次触发
        if delivery is None or delivery.response_payload is None:
            return _processing_response(workflow.id), True
        return dict(delivery.response_payload), True

    if duplicate:
        # 崩溃残留超 TTL：惰性 reclaim——删残留重登本次投递；并发争抢败者回落占位不重跑
        assert delivery is not None
        await db.delete(delivery)
        await db.commit()
        delivery, duplicate = await WebhookDeliveryRepository(db).reserve(
            workflow.id, dedup_key, key_source
        )
        if duplicate:
            return _processing_response(workflow.id), True

    assert delivery is not None  # duplicate=False 或 reclaim 胜出，必为新登记行
    await db.commit()  # 登记先落库，杜绝"两路同时通过守卫后各自执行"的双触发窗口
    payload = await runner()
    try:
        delivery.response_payload = payload
        await db.commit()
    except Exception:
        logger.exception(
            "webhook 投递响应回填失败 workflow_id=%s key=%s", workflow.id, dedup_key
        )
    return payload, False
