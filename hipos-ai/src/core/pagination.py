"""分页响应构造工具。"""

from typing import Any, TypeVar

T = TypeVar("T")


def paginate(items: list[T], total: int, page: int, page_size: int) -> dict[str, Any]:
    """构造统一分页响应：items/total/page/page_size/total_pages。"""
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
    }
