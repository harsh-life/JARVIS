"""Which site an outside request goes to, for "ask once" (docs/DECISION_REGISTER.md
HARD-AI-4).

A site is scheme, host and port: `https://news.example` does not cover
`http://news.example`, another port, or a subdomain. The URL is split by the same
standard-library parser the egress client uses (`server/net/client.py`), so what
is remembered is what would be contacted. Anything unusual (a non-ASCII host, no
host, a bad port) has no site here and is asked about every time.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?\Z")
_DEFAULT_PORT = {"http": 80, "https": 443}


def site_of(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except ValueError:
        return None
    if parts.scheme not in _DEFAULT_PORT or not _HOST.match(host):
        return None
    if port is None or port == _DEFAULT_PORT[parts.scheme]:
        return f"{parts.scheme}://{host}"
    return f"{parts.scheme}://{host}:{port}"


__all__ = ["site_of"]
