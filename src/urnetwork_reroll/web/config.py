"""Centralized operator environment configuration with validation and secret redaction."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from urnetwork_reroll.core.models import ServerLimits

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


def _parse_bool(name: str, value: str | None, default: bool) -> bool:
    if value is None or value.strip() == "":
        return default
    normalized = value.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    raise ValueError(
        f"Invalid boolean value for {name}: {value!r} (expected true/false, 1/0, yes/no, on/off)."
    )


def _parse_optional_bool(name: str, value: str | None) -> bool | None:
    if value is None or value.strip() == "":
        return None
    return _parse_bool(name, value, False)


def _parse_positive_int(name: str, value: str | None, default: int) -> int:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer value for {name}: {value!r}.") from exc
    if parsed < 1:
        raise ValueError(f"{name} must be >= 1, got {parsed}.")
    return parsed


def _parse_float(name: str, value: str | None, default: float, *, allow_zero: bool) -> float:
    if value is None or value.strip() == "":
        return default
    try:
        parsed = float(value.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid float value for {name}: {value!r}.") from exc
    if allow_zero:
        if parsed < 0:
            raise ValueError(f"{name} must be >= 0, got {parsed}.")
    elif parsed <= 0:
        raise ValueError(f"{name} must be > 0, got {parsed}.")
    return parsed


def default_frontend_dist_dir() -> Path:
    """Resolve <repo_root>/frontend/dist relative to src/urnetwork_reroll/web/config.py."""
    return Path(__file__).resolve().parents[3] / "frontend" / "dist"


@dataclass(frozen=True)
class Settings:
    """Validated operator configuration for the URnetwork Residential Proxy Reroller."""

    max_concurrent_hunts_per_ip: int = 1
    max_concurrent_hunts_global: int = 10
    max_rolls_default: int = 15
    max_rolls_hard_limit: int = 30
    session_idle_timeout_seconds: int = 900
    session_reaper_interval_seconds: float = 30.0
    unload_revoke_grace_seconds: float = 2.0
    trust_cf_connecting_ip: bool = False
    proxycheck_api_key: str | None = field(default=None, repr=False)
    cookie_secure: bool | None = None
    urnetwork_api_base: str = "https://api.bringyour.com"
    frontend_dist_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.max_concurrent_hunts_per_ip < 1:
            raise ValueError(
                f"MAX_CONCURRENT_HUNTS_PER_IP must be >= 1, got {self.max_concurrent_hunts_per_ip}."
            )
        if self.max_concurrent_hunts_global < 1:
            raise ValueError(
                f"MAX_CONCURRENT_HUNTS_GLOBAL must be >= 1, got {self.max_concurrent_hunts_global}."
            )
        if self.max_rolls_hard_limit < 1:
            raise ValueError(
                f"MAX_ROLLS_HARD_LIMIT must be >= 1, got {self.max_rolls_hard_limit}."
            )
        if self.max_rolls_default < 1:
            raise ValueError(
                f"MAX_ROLLS_DEFAULT must be >= 1, got {self.max_rolls_default}."
            )
        if self.session_idle_timeout_seconds < 1:
            raise ValueError(
                "SESSION_IDLE_TIMEOUT_SECONDS must be >= 1, "
                f"got {self.session_idle_timeout_seconds}."
            )
        if self.session_reaper_interval_seconds <= 0:
            raise ValueError(
                "SESSION_REAPER_INTERVAL_SECONDS must be > 0, "
                f"got {self.session_reaper_interval_seconds}."
            )
        if self.unload_revoke_grace_seconds < 0:
            raise ValueError(
                "UNLOAD_REVOKE_GRACE_SECONDS must be >= 0, "
                f"got {self.unload_revoke_grace_seconds}."
            )

        # Clamp default Rolls to operator hard limit so default requests stay valid.
        if self.max_rolls_default > self.max_rolls_hard_limit:
            object.__setattr__(self, "max_rolls_default", self.max_rolls_hard_limit)

        if self.proxycheck_api_key is not None:
            cleaned_key = self.proxycheck_api_key.strip() or None
            object.__setattr__(self, "proxycheck_api_key", cleaned_key)

        cleaned_base = self.urnetwork_api_base.strip().rstrip("/")
        object.__setattr__(self, "urnetwork_api_base", cleaned_base or "https://api.bringyour.com")

    def public_limits(self) -> ServerLimits:
        """Return non-sensitive runtime limits safe for API responses and UI clamping."""
        return ServerLimits(
            max_rolls_default=self.max_rolls_default,
            max_rolls_hard_limit=self.max_rolls_hard_limit,
            session_idle_timeout_seconds=self.session_idle_timeout_seconds,
            max_concurrent_hunts_per_ip=self.max_concurrent_hunts_per_ip,
            max_concurrent_hunts_global=self.max_concurrent_hunts_global,
        )

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        dist_override = (env.get("FRONTEND_DIST_DIR") or "").strip()
        raw_api_key = env.get("PROXYCHECK_API_KEY")
        return cls(
            max_concurrent_hunts_per_ip=_parse_positive_int(
                "MAX_CONCURRENT_HUNTS_PER_IP",
                env.get("MAX_CONCURRENT_HUNTS_PER_IP"),
                1,
            ),
            max_concurrent_hunts_global=_parse_positive_int(
                "MAX_CONCURRENT_HUNTS_GLOBAL",
                env.get("MAX_CONCURRENT_HUNTS_GLOBAL"),
                10,
            ),
            max_rolls_default=_parse_positive_int(
                "MAX_ROLLS_DEFAULT",
                env.get("MAX_ROLLS_DEFAULT"),
                15,
            ),
            max_rolls_hard_limit=_parse_positive_int(
                "MAX_ROLLS_HARD_LIMIT",
                env.get("MAX_ROLLS_HARD_LIMIT"),
                30,
            ),
            session_idle_timeout_seconds=_parse_positive_int(
                "SESSION_IDLE_TIMEOUT_SECONDS",
                env.get("SESSION_IDLE_TIMEOUT_SECONDS"),
                900,
            ),
            session_reaper_interval_seconds=_parse_float(
                "SESSION_REAPER_INTERVAL_SECONDS",
                env.get("SESSION_REAPER_INTERVAL_SECONDS"),
                30.0,
                allow_zero=False,
            ),
            unload_revoke_grace_seconds=_parse_float(
                "UNLOAD_REVOKE_GRACE_SECONDS",
                env.get("UNLOAD_REVOKE_GRACE_SECONDS"),
                2.0,
                allow_zero=True,
            ),
            trust_cf_connecting_ip=_parse_bool(
                "TRUST_CF_CONNECTING_IP",
                env.get("TRUST_CF_CONNECTING_IP"),
                False,
            ),
            proxycheck_api_key=raw_api_key.strip() if raw_api_key and raw_api_key.strip() else None,
            cookie_secure=_parse_optional_bool("COOKIE_SECURE", env.get("COOKIE_SECURE")),
            urnetwork_api_base=(
                env.get("URNETWORK_API_BASE") or "https://api.bringyour.com"
            ).rstrip("/"),
            frontend_dist_dir=Path(dist_override) if dist_override else None,
        )
