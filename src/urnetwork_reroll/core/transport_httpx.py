"""Production OutboundTransport backed by httpx.AsyncClient."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from urnetwork_reroll.core.boundaries import HttpResponse, TransportError


def sanitize_url_for_error(url: str) -> str:
    """Strip query strings, fragments, and userinfo from URLs before placing in errors/logs."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port is not None else host
    return urlunsplit((parts.scheme, netloc, parts.path, "", ""))


class HttpxOutboundTransport:
    """Async HTTP transport supporting direct and proxied requests with redirects enabled."""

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
        try:
            async with httpx.AsyncClient(
                proxy=proxy_url,
                follow_redirects=follow_redirects,
                timeout=timeout,
            ) as client:
                response = await client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    json=json_body,
                )
        except httpx.HTTPError as exc:
            safe_url = sanitize_url_for_error(url)
            raise TransportError(f"Outbound HTTP error for {method} {safe_url}") from exc

        return HttpResponse(
            status_code=response.status_code,
            text=response.text,
            headers={k.lower(): v for k, v in response.headers.items()},
        )
