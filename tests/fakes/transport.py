"""Fake OutboundTransport for high-seam tests without mocking internal modules."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from urnetwork_reroll.core.boundaries import HttpResponse, TransportError

HandlerFn = Callable[["RecordedRequest"], HttpResponse | Exception]


@dataclass(frozen=True)
class RecordedRequest:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    json_body: Any | None = None
    proxy_url: str | None = None
    timeout: float = 30.0
    follow_redirects: bool = True


class FakeOutboundTransport:
    """Scriptable in-memory OutboundTransport recording every outbound request."""

    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self._queues: dict[tuple[str, str], list[HttpResponse | Exception]] = {}
        self._handlers: dict[tuple[str, str], HandlerFn] = {}
        self._fallback: HandlerFn | None = None

    def enqueue(
        self,
        method: str,
        url: str,
        response: HttpResponse | Exception,
    ) -> None:
        key = (method.upper(), url)
        self._queues.setdefault(key, []).append(response)

    def enqueue_json(
        self,
        method: str,
        url: str,
        payload: Any,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.enqueue(
            method,
            url,
            HttpResponse(
                status_code=status_code,
                text=json.dumps(payload),
                headers={"content-type": "application/json", **(headers or {})},
            ),
        )

    def set_handler(self, method: str, url: str, handler: HandlerFn) -> None:
        self._handlers[(method.upper(), url)] = handler

    def set_json_handler(
        self,
        method: str,
        url: str,
        payload: Any,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        resp = HttpResponse(
            status_code=status_code,
            text=json.dumps(payload),
            headers={"content-type": "application/json", **(headers or {})},
        )
        self.set_handler(method, url, lambda _req, r=resp: r)

    def set_fallback(self, handler: HandlerFn) -> None:
        self._fallback = handler

    def requests_for(self, method: str, url: str) -> list[RecordedRequest]:
        m = method.upper()
        return [r for r in self.requests if r.method == m and r.url == url]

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
    ) -> HttpResponse:
        recorded = RecordedRequest(
            method=method.upper(),
            url=url,
            headers=dict(headers or {}),
            json_body=json_body,
            proxy_url=proxy_url,
            timeout=timeout,
            follow_redirects=follow_redirects,
        )
        self.requests.append(recorded)

        key = (recorded.method, url)
        queue = self._queues.get(key)
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item

        handler = self._handlers.get(key) or self._fallback
        if handler is None:
            raise TransportError(f"Unstubbed outbound request: {recorded.method} {url}")

        result = handler(recorded)
        if isinstance(result, Exception):
            raise result
        return result
