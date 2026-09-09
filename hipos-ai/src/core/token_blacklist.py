"""Token 吊销黑名单 —— 内存存储，进程重启后清空。"""

_blacklist: set[str] = set()


def is_blacklisted(jti: str) -> bool:
    """判断 JTI 是否已被吊销。

    Args:
        jti: JWT 的唯一标识（JWT ID）。

    Returns:
        bool: 在黑名单中返回 True，否则返回 False。
    """
    return jti in _blacklist


def blacklist(jti: str) -> None:
    """将 JTI 加入吊销黑名单（内存存储，进程重启后清空）。

    Args:
        jti: 要吊销的 JWT ID。
    """
    _blacklist.add(jti)
