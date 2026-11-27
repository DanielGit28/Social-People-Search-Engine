"""Client IP for rate limiting. Behind CloudFront the socket peer is always a CloudFront IP."""

import ipaddress


def _strip_port(value: str) -> str:
    value = value.strip()
    if value.startswith("["):  # "[2001:db8::1]:443"
        return value[1 : value.index("]")]
    if value.count(":") == 1:  # "1.2.3.4:5678"
        return value.split(":", 1)[0]
    return value  # bare IPv4 or IPv6


def _valid(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def client_ip(headers: dict[str, str], peer: str | None, trust_proxy: bool) -> str:
    """`headers` keys must be lowercase.

    trust_proxy=True (cloud): CloudFront-Viewer-Address, else the right-most X-Forwarded-For
    entry (the one our trusted proxy appended). trust_proxy=False (local): the socket peer.
    """
    if trust_proxy:
        if (cf := headers.get("cloudfront-viewer-address")) and (ip := _valid(_strip_port(cf))):
            return ip
        xff = headers.get("x-forwarded-for")
        if xff and (ip := _valid(_strip_port(xff.split(",")[-1]))):
            return ip
    return (peer and _valid(peer)) or peer or "unknown"
