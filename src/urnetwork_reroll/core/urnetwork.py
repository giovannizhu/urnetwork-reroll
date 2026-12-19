"""URnetwork upstream API adapter over the OutboundTransport seam."""

from __future__ import annotations

import json
import uuid
from typing import Any

from urnetwork_reroll.core.boundaries import OutboundTransport, TransportError
from urnetwork_reroll.core.models import LocationOption, ProxySummary, RedeemedSession

SINGLE_EXIT_PROFILE: dict[str, Any] = {
    "window_type": "quality",
    "window_size": {
        "window_size_min": 1,
        "window_size_max": 1,
        "window_size_hard_max": 1,
    },
}


class URnetworkError(Exception):
    """Base error raised by the URnetwork API adapter."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


class InvalidAuthCodeError(URnetworkError):
    def __init__(self, message: str = "Auth Code is invalid, expired, or already used.") -> None:
        super().__init__("INVALID_AUTH_CODE", message)


class AuthCodeConflictError(URnetworkError):
    def __init__(self, message: str = "Auth Code redemption conflicted; please retry.") -> None:
        super().__init__("AUTH_CODE_CONFLICT", message)


class SessionLimitReachedError(URnetworkError):
    def __init__(
        self,
        message: str = "URnetwork active session limit reached; revoke an old session first.",
    ) -> None:
        super().__init__("SESSION_LIMIT_REACHED", message)


class SessionExpiredError(URnetworkError):
    def __init__(self, message: str = "Session has expired or been revoked.") -> None:
        super().__init__("SESSION_EXPIRED", message)


class UpstreamError(URnetworkError):
    def __init__(self, message: str = "Upstream URnetwork service error.") -> None:
        super().__init__("UPSTREAM_ERROR", message)


class RateLimitedError(URnetworkError):
    def __init__(
        self,
        message: str = "URnetwork Proxy creation rate limit reached (5 per minute).",
        *,
        cooldown_seconds: int = 65,
    ) -> None:
        super().__init__("RATE_LIMITED", message)
        self.cooldown_seconds = cooldown_seconds


def _safe_json(text: str) -> dict[str, Any]:
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _extract_error_code_and_message(data: dict[str, Any]) -> tuple[str, str]:
    err = data.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or data.get("code") or "").strip().lower()
        msg = str(err.get("message") or data.get("message") or "").strip()
        return code, msg
    code = str(data.get("code") or "").strip().lower()
    msg = str(data.get("message") or (err if isinstance(err, str) else "") or "").strip()
    return code, msg


def _is_session_limit_error(code: str, msg: str) -> bool:
    lowered = msg.lower()
    return (
        code == "session_limit_reached"
        or "session_limit" in lowered
        or "session limit" in lowered
        or "too many sessions" in lowered
    )


def _is_conflict_error(code: str, msg: str) -> bool:
    lowered = msg.lower()
    return code == "request_id_conflict" or "request_id" in lowered or "conflict" in lowered


def _is_rate_limit_error(code: str, msg: str) -> bool:
    lowered = msg.lower()
    return (
        code in ("rate_limited", "rate_limit", "too_many_requests")
        or "a minute" in lowered
        or "per minute" in lowered
        or "rate limit" in lowered
        or "too many" in lowered
    )


def _build_proxy_summary(client_entry: dict[str, Any]) -> ProxySummary:
    pc = client_entry.get("proxy_client") or {}
    auth_token = pc.get("auth_token")
    proxy_host = pc.get("proxy_host")
    http_proxy_port = pc.get("http_proxy_port")

    http_basic_url: str | None = None
    if auth_token and proxy_host and http_proxy_port:
        http_basic_url = f"http://{auth_token}:@{proxy_host}:{http_proxy_port}"
    elif pc.get("http_proxy_url"):
        http_basic_url = str(pc["http_proxy_url"])

    https_proxy_url = str(pc.get("https_proxy_url") or http_basic_url or "")
    curl_command = f"curl -x {https_proxy_url} https://api.ipify.org" if https_proxy_url else None

    return ProxySummary(
        client_id=str(client_entry.get("client_id") or pc.get("client_id") or ""),
        description=str(client_entry.get("description") or ""),
        https_proxy_url=https_proxy_url,
        http_basic_url=http_basic_url,
        curl_command=curl_command,
        created_at=client_entry.get("create_time") or pc.get("create_time"),
    )


class URnetworkClient:
    """Async client for URnetwork endpoints using the injectable OutboundTransport."""

    def __init__(
        self,
        transport: OutboundTransport,
        base_url: str = "https://api.bringyour.com",
    ) -> None:
        self._transport = transport
        self._base_url = base_url.rstrip("/")

    async def redeem_auth_code(self, auth_code: str) -> RedeemedSession:
        cleaned = auth_code.strip()
        if not cleaned:
            raise InvalidAuthCodeError()

        request_id = str(uuid.uuid4())
        try:
            resp = await self._transport.request(
                "POST",
                f"{self._base_url}/auth/code-login",
                json_body={"auth_code": cleaned, "request_id": request_id},
            )
        except TransportError as exc:
            raise UpstreamError("Unable to reach URnetwork service.") from exc

        data = _safe_json(resp.text)
        code, msg = _extract_error_code_and_message(data)

        if resp.status_code == 409:
            if _is_session_limit_error(code, msg):
                raise SessionLimitReachedError()
            raise AuthCodeConflictError()

        if resp.status_code in (400, 401, 403, 404):
            if _is_session_limit_error(code, msg):
                raise SessionLimitReachedError()
            raise InvalidAuthCodeError()

        if resp.status_code >= 500 or resp.status_code != 200:
            raise UpstreamError("URnetwork returned an unexpected error.")

        if data.get("error"):
            if _is_session_limit_error(code, msg):
                raise SessionLimitReachedError()
            if _is_conflict_error(code, msg):
                raise AuthCodeConflictError()
            raise InvalidAuthCodeError()

        by_jwt = data.get("by_jwt")
        if not isinstance(by_jwt, str) or not by_jwt.strip():
            raise InvalidAuthCodeError()

        upstream_session_id = await self.get_current_session_id(by_jwt)
        return RedeemedSession(by_jwt=by_jwt, upstream_session_id=upstream_session_id)

    async def get_current_session_id(self, by_jwt: str) -> str | None:
        try:
            resp = await self._transport.request(
                "GET",
                f"{self._base_url}/network/sessions",
                headers={"Authorization": f"Bearer {by_jwt}"},
            )
        except TransportError:
            return None

        if resp.status_code != 200:
            return None

        data = _safe_json(resp.text)
        current_id = data.get("current_session_id")
        if isinstance(current_id, str) and current_id.strip():
            return current_id.strip()

        sessions = data.get("sessions")
        if isinstance(sessions, list):
            for entry in sessions:
                if isinstance(entry, dict) and entry.get("current") is True:
                    sid = entry.get("session_id")
                    if isinstance(sid, str) and sid.strip():
                        return sid.strip()
        return None

    async def revoke_session(self, by_jwt: str, session_id: str | None = None) -> bool:
        target_session_id = session_id
        if not target_session_id:
            target_session_id = await self.get_current_session_id(by_jwt)
        if not target_session_id:
            return False

        try:
            resp = await self._transport.request(
                "POST",
                f"{self._base_url}/network/revoke-session",
                headers={"Authorization": f"Bearer {by_jwt}"},
                json_body={
                    "session_id": target_session_id,
                    "operation_id": str(uuid.uuid4()),
                },
            )
        except TransportError:
            return False

        return resp.status_code in (200, 202, 401, 404)

    async def list_proxies(self, by_jwt: str) -> list[ProxySummary]:
        try:
            resp = await self._transport.request(
                "GET",
                f"{self._base_url}/network/proxies",
                headers={"Authorization": f"Bearer {by_jwt}"},
            )
        except TransportError as exc:
            raise UpstreamError("Unable to reach URnetwork service.") from exc

        if resp.status_code in (401, 403):
            raise SessionExpiredError()

        if resp.status_code >= 500 or resp.status_code != 200:
            raise UpstreamError("URnetwork failed to list proxies.")

        data = _safe_json(resp.text)
        if data.get("error"):
            _, msg = _extract_error_code_and_message(data)
            if "unauthorized" in msg.lower() or "expired" in msg.lower():
                raise SessionExpiredError()
            raise UpstreamError("URnetwork failed to list proxies.")

        clients = data.get("clients")
        if not isinstance(clients, list):
            return []

        return [
            _build_proxy_summary(entry)
            for entry in clients
            if isinstance(entry, dict) and entry.get("proxy_client")
        ]

    async def get_provider_locations(self) -> list[LocationOption]:
        try:
            resp = await self._transport.request(
                "GET",
                f"{self._base_url}/network/provider-locations",
            )
        except TransportError as exc:
            raise UpstreamError("Unable to reach URnetwork provider locations catalog.") from exc

        if resp.status_code != 200:
            raise UpstreamError("URnetwork failed to load provider locations.")

        data = _safe_json(resp.text)
        raw_locations = data.get("locations")
        if not isinstance(raw_locations, list):
            return []

        by_code: dict[str, LocationOption] = {}
        for item in raw_locations:
            if not isinstance(item, dict):
                continue
            if str(item.get("location_type") or "").strip().lower() != "country":
                continue
            location_id = str(item.get("location_id") or "").strip()
            country_code = str(item.get("country_code") or "").strip().upper()
            name = str(item.get("name") or "").strip()
            if not location_id or not country_code or not name:
                continue
            raw_count = item.get("provider_count", 0)
            try:
                provider_count = int(raw_count) if raw_count is not None else 0
            except (TypeError, ValueError):
                provider_count = 0
            stable = bool(item.get("stable", True))
            option = LocationOption(
                location_id=location_id,
                country_code=country_code,
                name=name,
                provider_count=provider_count,
                stable=stable,
            )
            existing = by_code.get(country_code)
            if existing is None or option.provider_count > existing.provider_count:
                by_code[country_code] = option

        return sorted(by_code.values(), key=lambda c: c.name.lower())

    async def remove_client(self, by_jwt: str, client_id: str) -> None:
        try:
            resp = await self._transport.request(
                "POST",
                f"{self._base_url}/network/remove-client",
                headers={"Authorization": f"Bearer {by_jwt}"},
                json_body={"client_id": client_id},
            )
        except TransportError as exc:
            raise UpstreamError("Unable to reach URnetwork service while removing Proxy.") from exc

        if resp.status_code in (401, 403):
            raise SessionExpiredError()

        if resp.status_code != 200:
            raise UpstreamError("URnetwork failed to remove Proxy.")

        data = _safe_json(resp.text)
        if data.get("error"):
            _, msg = _extract_error_code_and_message(data)
            if "unauthorized" in msg.lower() or "expired" in msg.lower():
                raise SessionExpiredError()
            raise UpstreamError(msg or "URnetwork failed to remove Proxy.")

    async def create_proxy_client(
        self,
        by_jwt: str,
        location_id: str,
        *,
        description: str = "HTTPS proxy",
    ) -> str:
        payload = {
            "description": description,
            "device_spec": "resident proxy",
            "proxy_config": {
                "enable_wg": False,
                "initial_device_state": {
                    "location": {"connect_location_id": {"location_id": location_id}},
                    "performance_profile": SINGLE_EXIT_PROFILE,
                },
            },
        }
        try:
            resp = await self._transport.request(
                "POST",
                f"{self._base_url}/network/auth-client",
                headers={"Authorization": f"Bearer {by_jwt}"},
                json_body=payload,
            )
        except TransportError as exc:
            raise UpstreamError("Unable to reach URnetwork service while creating Proxy.") from exc

        data = _safe_json(resp.text)
        code, msg = _extract_error_code_and_message(data)

        if resp.status_code == 429 or _is_rate_limit_error(code, msg):
            raise RateLimitedError(
                msg or "URnetwork Proxy creation rate limit reached (5 per minute)."
            )

        if resp.status_code in (401, 403):
            raise SessionExpiredError()

        if resp.status_code != 200:
            raise UpstreamError(msg or "URnetwork failed to create Proxy.")

        if data.get("error"):
            if "unauthorized" in msg.lower() or "expired" in msg.lower():
                raise SessionExpiredError()
            raise UpstreamError(msg or "URnetwork failed to create Proxy.")

        client_id = data.get("client_id")
        if not isinstance(client_id, str) or not client_id.strip():
            proxy_result = data.get("proxy_config_result")
            if isinstance(proxy_result, dict):
                client_id = proxy_result.get("client_id")
        return str(client_id or "").strip()
