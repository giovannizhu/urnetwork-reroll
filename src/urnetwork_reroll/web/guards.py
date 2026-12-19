"""In-memory Hunt concurrency guards and Cloudflare visitor IP resolution."""

from __future__ import annotations

from fastapi import Request

CONCURRENT_HUNT_IP_LIMIT = "CONCURRENT_HUNT_IP_LIMIT"
CONCURRENT_HUNT_GLOBAL_LIMIT = "CONCURRENT_HUNT_GLOBAL_LIMIT"


class ConcurrencyLimitError(Exception):
    """Raised when an incoming Hunt exceeds per-IP or global concurrency caps."""

    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message


def resolve_client_ip(request: Request, *, trust_cf_connecting_ip: bool) -> str:
    """Resolve visitor IP using CF-Connecting-IP only when explicitly trusted."""
    if trust_cf_connecting_ip:
        cf_header = request.headers.get("cf-connecting-ip")
        if cf_header:
            candidate = cf_header.split(",", 1)[0].strip()
            if candidate:
                return candidate

    if request.client is not None and request.client.host:
        peer_host = request.client.host.strip()
        if peer_host:
            return peer_host

    return "unknown"


class HuntSlot:
    """Acquired concurrency slot with idempotent release semantics."""

    def __init__(self, guard: HuntConcurrencyGuard, client_ip: str) -> None:
        self._guard = guard
        self._client_ip = client_ip
        self._released = False

    @property
    def client_ip(self) -> str:
        return self._client_ip

    @property
    def released(self) -> bool:
        return self._released

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._guard._release(self._client_ip)


class HuntConcurrencyGuard:
    """Atomic in-memory per-IP and global concurrency limiter for active Hunts."""

    def __init__(self, *, max_per_ip: int = 1, max_global: int = 10) -> None:
        if max_per_ip < 1:
            raise ValueError(f"max_per_ip must be >= 1, got {max_per_ip}.")
        if max_global < 1:
            raise ValueError(f"max_global must be >= 1, got {max_global}.")
        self._max_per_ip = max_per_ip
        self._max_global = max_global
        self._active_global = 0
        self._active_by_ip: dict[str, int] = {}

    @property
    def active_global(self) -> int:
        return self._active_global

    def active_for_ip(self, client_ip: str) -> int:
        return self._active_by_ip.get(client_ip, 0)

    def acquire(self, client_ip: str) -> HuntSlot:
        """Atomically check per-IP and global caps and reserve a Hunt slot."""
        current_for_ip = self._active_by_ip.get(client_ip, 0)
        if current_for_ip >= self._max_per_ip:
            raise ConcurrencyLimitError(
                CONCURRENT_HUNT_IP_LIMIT,
                (
                    f"Per-IP concurrent Hunt limit reached ({self._max_per_ip}). "
                    "Wait for the active Hunt to finish before starting another."
                ),
            )

        if self._active_global >= self._max_global:
            raise ConcurrencyLimitError(
                CONCURRENT_HUNT_GLOBAL_LIMIT,
                (
                    f"Global concurrent Hunt limit reached ({self._max_global}). "
                    "Please try again shortly."
                ),
            )

        self._active_by_ip[client_ip] = current_for_ip + 1
        self._active_global += 1
        return HuntSlot(self, client_ip)

    def _release(self, client_ip: str) -> None:
        if self._active_global > 0:
            self._active_global -= 1
        current_for_ip = self._active_by_ip.get(client_ip, 0)
        if current_for_ip <= 1:
            self._active_by_ip.pop(client_ip, None)
        else:
            self._active_by_ip[client_ip] = current_for_ip - 1
