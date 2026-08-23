from __future__ import annotations

import ipaddress
from urllib.parse import urlparse


def is_loopback_url(url: str) -> bool:
    """Return True when url points at localhost only."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def require_loopback_url(url: str, *, label: str, allow_remote: bool = False) -> str:
    cleaned = url.strip()
    if not cleaned:
        raise ValueError(f"{label} must not be empty.")
    if allow_remote or is_loopback_url(cleaned):
        return cleaned
    raise ValueError(f"{label} must use localhost (127.0.0.1); got {cleaned!r}.")
