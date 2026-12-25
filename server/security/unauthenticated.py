"""How many audit rows callers nobody has authenticated may cause.

`AuditEvent` is append-only, and a refused token, proof or login each writes one
row. Anyone who can reach the server can cause those, so without a limit they
could fill the store. This keeps the record of an attack (the first rows, then a
count of what was left out) while bounding its size.

It never decides anything: a refused request is refused the same way whether or
not a row is written for it. State is in memory and per process.
"""

from __future__ import annotations

import ipaddress
import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable

logger = logging.getLogger("hypermind.security.audit")

WINDOW_SECONDS = 60.0
MAX_ROWS_PER_ADDRESS = 20
MAX_ROWS_PER_ACTION = 120

_IPV6_LOOPBACK = "::/64"  # `address_group("::1")`


def address_group(host: str | None) -> str | None:
    """The key one caller is counted under: an IPv4 address, or an IPv6 /64
    (one customer usually holds a whole /64). `None` for an unknown address."""

    if not host:
        return None
    try:
        address = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.ip_network((address, 64), strict=False))
    return str(address)


def is_local(host: str | None) -> bool:
    """Loopback or unknown: every caller may share it (a proxy that does not
    forward addresses), so a per-address limit would lock everyone out at once."""

    group = address_group(host)
    return group is None or group == _IPV6_LOOPBACK or (
        "/" not in group and ipaddress.ip_address(group).is_loopback)


@dataclass
class _Window:
    started: float
    written: int = 0
    by_address: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    suppressed: int = 0


class UnauthenticatedAuditBudget:
    """Counted per action, so a flood of one kind of refusal (bad user tokens)
    never hides another (a guess at the superuser credential)."""

    def __init__(
        self, *, per_address: int = MAX_ROWS_PER_ADDRESS, per_action: int = MAX_ROWS_PER_ACTION,
        window_seconds: float = WINDOW_SECONDS, clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._per_address = per_address
        self._per_action = per_action
        self._window_seconds = window_seconds
        self._clock = clock
        self._windows: dict[str, _Window] = {}

    def admit(self, action: str, host: str | None) -> tuple[bool, int]:
        """`(write this row?, rows left out since the last window that ended)`.

        The second value is non-zero once, on the first row of a new window."""

        now = self._clock()
        window = self._windows.get(action)
        owed = 0
        if window is None or now - window.started >= self._window_seconds:
            owed = window.suppressed if window is not None else 0
            window = self._windows[action] = _Window(started=now)
        group = address_group(host) or "unknown"
        # An address is remembered only when a row is written for it, so this
        # map never holds more than `per_action` entries.
        if window.written >= self._per_action or window.by_address.get(group, 0) >= self._per_address:
            if window.suppressed == 0:
                logger.warning("audit rows for %s reached their limit; further ones are counted, not written",
                               action)
            window.suppressed += 1
            return False, 0
        window.written += 1
        window.by_address[group] += 1
        return True, owed


class AddressLimit:
    """At most `limit` calls per address in a sliding-by-window period. For a
    public endpoint that stores something. Loopback and unknown addresses are
    not limited here (`is_local`); the endpoint's own total bounds them."""

    def __init__(self, *, limit: int, window_seconds: float, max_addresses: int = 10_000,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit
        self._window_seconds = window_seconds
        self._max_addresses = max_addresses
        self._clock = clock
        self._seen: dict[str, tuple[float, int]] = {}

    def allow(self, host: str | None) -> bool:
        if is_local(host):
            return True
        key = address_group(host)
        assert key is not None
        now = self._clock()
        started, count = self._seen.get(key, (now, 0))
        if now - started >= self._window_seconds:
            started, count = now, 0
        if count >= self._limit:
            return False
        if key not in self._seen and len(self._seen) >= self._max_addresses:
            self._seen = {k: v for k, v in self._seen.items() if now - v[0] < self._window_seconds}
            while len(self._seen) >= self._max_addresses:
                self._seen.pop(next(iter(self._seen)))
        self._seen[key] = (started, count + 1)
        return True


class ConnectionSlots:
    """How many connections may be open at once before they have authenticated."""

    def __init__(self, *, total: int, per_address: int) -> None:
        self._total = total
        self._per_address = per_address
        self._open = 0
        self._by_address: dict[str, int] = {}

    def acquire(self, host: str | None) -> bool:
        key = address_group(host) or "unknown"
        if self._open >= self._total:
            return False
        if not is_local(host) and self._by_address.get(key, 0) >= self._per_address:
            return False
        self._open += 1
        self._by_address[key] = self._by_address.get(key, 0) + 1
        return True

    def release(self, host: str | None) -> None:
        key = address_group(host) or "unknown"
        self._open -= 1
        left = self._by_address[key] - 1
        if left:
            self._by_address[key] = left
        else:
            del self._by_address[key]


__all__ = ["AddressLimit", "ConnectionSlots", "UnauthenticatedAuditBudget", "address_group", "is_local"]
