"""Shared domain models aligned with GLOSSARY.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

StageStatus = Literal["pass", "fail", "info", "degraded", "error"]
HuntEventType = Literal[
    "hunt_started",
    "roll_started",
    "roll_progress",
    "rate_limited",
    "roll_result",
    "hunt_succeeded",
    "hunt_exhausted",
    "hunt_cancelled",
    "hunt_error",
]


@dataclass(frozen=True)
class RedeemedSession:
    """In-memory URnetwork Session credential redeemed from an Auth Code."""

    by_jwt: str = field(repr=False)
    upstream_session_id: str | None = None


class ProxySummary(BaseModel):
    """Summary of an active URnetwork Proxy attached to a Session."""

    client_id: str
    description: str
    https_proxy_url: str
    http_basic_url: str | None = None
    curl_command: str | None = None
    created_at: str | None = None


class ServerLimits(BaseModel):
    """Non-sensitive server-enforced Hunt and Session limits exposed to clients."""

    max_rolls_default: int = 15
    max_rolls_hard_limit: int = 30
    session_idle_timeout_seconds: int = 900
    max_concurrent_hunts_per_ip: int = 1
    max_concurrent_hunts_global: int = 10


class HealthResponse(BaseModel):
    """Public health check payload including non-sensitive runtime limits."""

    status: Literal["ok"] = "ok"
    limits: ServerLimits


class SessionOverviewResponse(BaseModel):
    """Current Session status and active Proxy overview."""

    connected: bool
    proxy_count: int
    proxies: list[ProxySummary]
    pro_multi_proxy_blocked: bool
    limits: ServerLimits


class RevokeResponse(BaseModel):
    """Result of revoking a Session."""

    revoked: bool


class ErrorResponse(BaseModel):
    """Structured error response with stable machine-readable error_code."""

    error_code: str
    message: str



class StageOutcome(BaseModel):
    """Structured result emitted by a single ScreeningStage."""

    stage: str
    status: StageStatus
    reason: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class ExitDiagnostics(BaseModel):
    """Transparent diagnostic fields surfaced as badges without hard-failing in v1."""

    ippure_fraud_score: int | None = None
    ippure_is_residential: bool | None = None
    ippure_is_broadcast: bool | None = None
    proxycheck_type: str | None = None
    proxycheck_proxy: str | None = None
    proxycheck_risk: int | None = None
    proxycheck_devices_address: int | None = None
    proxycheck_devices_subnet: int | None = None
    scamalytics_score: int | None = None
    scamalytics_risk: str | None = None
    scamalytics_blacklisted: bool | None = None
    rdap_port43: str | None = None


class ExitReport(BaseModel):
    """Aggregated Exit screening verdict, metadata, per-stage outcomes, and diagnostics."""

    ip: str | None = None
    observed_ips: list[str] = Field(default_factory=list)
    passed: bool
    degraded: bool = False
    exit_drift: bool = False
    isp: str | None = None
    asn: str | None = None
    city: str | None = None
    region: str | None = None
    country_code: str | None = None
    stages: dict[str, StageOutcome] = Field(default_factory=dict)
    diagnostics: ExitDiagnostics = Field(default_factory=ExitDiagnostics)


class ProxyCheckResponse(BaseModel):
    """Response payload for non-destructive inspection of the current Proxy."""

    proxy: ProxySummary
    report: ExitReport


class LocationOption(BaseModel):
    """Normalized country option from URnetwork's provider-locations catalog."""

    location_id: str
    country_code: str
    name: str
    provider_count: int = 0
    stable: bool = True


class LocationsResponse(BaseModel):
    """Cached country locations catalog and server Hunt limits."""

    countries: list[LocationOption]
    default_country_code: str = "US"
    limits: ServerLimits


class HuntEvent(BaseModel):
    """Typed lifecycle event emitted by HuntEngine and streamed over SSE."""

    event: HuntEventType
    data: dict[str, Any] = Field(default_factory=dict)


class CancelHuntResponse(BaseModel):
    """Result of requesting cancellation of an active Hunt."""

    cancelled: bool
