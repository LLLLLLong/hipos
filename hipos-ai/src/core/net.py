"""网络目标校验 —— SSRF 防护：仅允许公网 http/https 地址（HTTP 节点与连接器复用）。"""

import ipaddress
import socket
import urllib.parse


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """判断 IP 是否命中内网/本机/链路本地等禁止访问网段（SSRF 防护核心判定）。"""
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_multicast
    )


def validate_url(url: str) -> None:
    """校验 URL 目标地址：非 http/https、缺主机、localhost、内网/环回/链路本地均拒绝。

    域名分支做 DNS 解析，解析出的任一 IP 命中内网段即拒绝（防域名指向内网绕过）。

    Raises:
        ValueError: URL 不合规（固定文案，不泄露内部细节）。
    """
    try:
        parsed = urllib.parse.urlparse(url)
    except ValueError:
        raise ValueError("URL 格式不合法") from None
    if parsed.scheme not in ("http", "https"):
        raise ValueError("URL 仅支持 http/https")
    host = parsed.hostname
    if not host:
        raise ValueError("URL 缺少主机名")
    if host.lower() in {"localhost", "0.0.0.0"}:
        raise ValueError("禁止访问本地地址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError:
            raise ValueError("域名解析失败") from None
        for info in infos:
            # typeshed 将 sockaddr 首元素标为 str | int，实际恒为 host 字符串
            addr = str(info[4][0]).split("%")[0]
            if _is_blocked_ip(ipaddress.ip_address(addr)):
                raise ValueError("禁止访问内网地址") from None
    else:
        if _is_blocked_ip(ip):
            raise ValueError("禁止访问内网地址")
