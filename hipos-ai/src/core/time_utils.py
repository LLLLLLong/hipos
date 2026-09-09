"""时间工具 —— DB 侧时区约定的唯一入口。

PG 的 TIMESTAMP WITHOUT TIME ZONE 列存 naive 时间戳（UTC）。asyncpg 把
aware datetime 参数绑定到 naive 列会抛 DataError（无法比较 offset-naive 与
offset-aware）。因此所有触达 DB 的时间值必须为 naive UTC；响应侧如需带时区
的 ISO 串，仍用 datetime.now(timezone.utc)。
"""

from datetime import datetime, timezone


def utcnow() -> datetime:
    """当前 UTC 时间（naive，无 tzinfo），供 DB 查询/写入使用。"""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def start_of_today() -> datetime:
    """当日 0 点（naive UTC），"今日"统计的起点。"""
    return utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
