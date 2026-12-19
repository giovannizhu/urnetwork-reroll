"""Confirmed test seams: Outbound Network Boundary and Clock / Sleep Boundary."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class TransportError(Exception):
    """Raised when an outbound HTTP request fails due to network or timeout errors."""


@dataclass(frozen=True)
class HttpResponse:
    """Minimal immutable response returned by OutboundTransport."""

    status_code: int
    text: str
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        return json.loads(self.text)


@runtime_checkable
class OutboundTransport(Protocol):
    """Seam 1: Single injectable boundary for all outbound HTTP and proxied calls."""

    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: Any | None = None,
        proxy_url: str | None = None,
        timeout: float = 30.0,
        follow_redirects: bool = True,
    ) -> HttpResponse: ...


@runtime_checkable
class Clock(Protocol):
    """Seam 2: Injectable monotonic clock and cancellable async sleeper."""

    def now(self) -> float: ...

    async def sleep(
        self,
        seconds: float,
        *,
        cancel_event: asyncio.Event | None = None,
    ) -> bool:
        """Sleep up to `seconds`. Returns False if interrupted by `cancel_event`."""
        ...


class SystemClock:
    """Production Clock backed by `time.monotonic` and `asyncio`."""

    def now(self) -> float:
        return time.monotonic()

    async def sleep(
        self,
        seconds: float,
        *,
        cancel_event: asyncio.Event | None = None,
    ) -> bool:
        if cancel_event is not None and cancel_event.is_set():
            return False
        if seconds <= 0:
            return True
        if cancel_event is None:
            await asyncio.sleep(seconds)
            return True
        try:
            await asyncio.wait_for(cancel_event.wait(), timeout=seconds)
            return False
        except TimeoutError:
            return True
