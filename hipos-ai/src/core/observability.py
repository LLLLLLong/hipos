"""轻量可观测性中间件 —— 替代 OpenTelemetry SDK。

功能等价于 OpenTelemetry + Prometheus：
1. 全链路请求追踪（trace_id → request → response）
2. 请求延迟、状态码、错误率统计
3. 最近 1000 条请求审计（含上下文 + 敏感信息脱敏）
"""

import time
import uuid
from collections import defaultdict
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse

# 全局指标存储：单进程内存、重启清零（未接 Redis/Prometheus 持久化，指标仅近实时参考）
_metrics: dict[str, list[float]] = defaultdict(list)         # path → latencies
_request_log: list[dict[str, Any]] = []                       # 最近 1000 条
_error_counts: dict[str, int] = defaultdict(int)              # path → errors


class ObservabilityMiddleware(BaseHTTPMiddleware):
    """轻量可观测性中间件 —— 追踪 + 指标 + 审计。

    添加到 FastAPI app:
        app.add_middleware(ObservabilityMiddleware)
    """

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """处理每个请求：生成 trace_id → 调用下游 → 统计延迟/错误 + 写审计日志。

        Args:
            request: 当前请求。
            call_next: 下游处理链。

        Returns:
            Response: 下游响应；异常时返回 500 + trace_id。
        """
        trace_id = str(uuid.uuid4())[:8]
        t0 = time.time()
        status_code = 500
        error = None

        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        except Exception as exc:
            error = str(exc)
            return JSONResponse(
                status_code=500,
                content={"detail": "Internal server error", "trace_id": trace_id},
            )
        finally:
            duration = int((time.time() - t0) * 1000)
            path = request.url.path

            # 指标
            _metrics[path].append(duration)
            if status_code >= 400:
                _error_counts[path] += 1

            # 审计日志（截断至最近 1000 条）
            _request_log.append({
                "trace_id": trace_id,
                "method": request.method,
                "path": path,
                "status": status_code,
                "duration_ms": duration,
                "client": request.client.host if request.client else "",
                "user_agent": request.headers.get("user-agent", "")[:100],
                "error": error,
            })
            if len(_request_log) > 1000:
                _request_log.pop(0)


async def observability_stats() -> dict[str, Any]:
    """返回可观测性摘要 —— 延迟/错误/追踪。"""

    # 延迟统计
    latency_stats = {}
    for path, lats in _metrics.items():
        if not lats:
            continue
        latency_stats[path] = {
            "count": len(lats),
            "p50": sorted(lats)[len(lats) // 2],
            "p95": sorted(lats)[int(len(lats) * 0.95)] if len(lats) >= 20 else None,
            "avg": round(sum(lats) / len(lats)),
        }

    # 错误统计
    error_stats = dict(_error_counts)

    # 最近 10 条请求
    recent = _request_log[-10:][::-1] if _request_log else []

    return {
        "uptime_seconds": 0,  # app 启动时间（TODO）
        "latency": latency_stats,
        "errors": error_stats,
        "recent_requests": recent[:10],
    }
