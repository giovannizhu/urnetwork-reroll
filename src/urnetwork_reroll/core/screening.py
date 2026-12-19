"""Pluggable Exit screening pipeline and Residential classification rules (zero web imports)."""

from __future__ import annotations

import asyncio
import html
import json
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable
from urllib.parse import quote

from urnetwork_reroll.core.boundaries import OutboundTransport, TransportError
from urnetwork_reroll.core.models import (
    ExitDiagnostics,
    ExitReport,
    ProxySummary,
    StageOutcome,
)

ECHO_URLS: tuple[str, ...] = (
    "https://api.ipify.org",
    "https://ipinfo.io/ip",
    "https://ip.sb",
    "https://ident.me",
    "http://api.ipify.org",
)
IPPURE_URL = "https://my.ippure.com/v1/info"
PROXYCHECK_BASE_URL = "https://proxycheck.io/v2"
SCAMALYTICS_BASE_URL = "https://scamalytics.com/ip"
RDAP_BASE_URL = "https://rdap.arin.net/registry/ip"

# Exact 26 home ISP keywords migrated from legacy reroll.py.
HOME_ISPS: tuple[str, ...] = (
    "cox",
    "comcast",
    "charter",
    "spectrum",
    "verizon",
    "at&t",
    "frontier",
    "centurylink",
    "lumen",
    "t-mobile",
    "optimum",
    "altice",
    "windstream",
    "mediacom",
    "rcn",
    "wow",
    "suddenlink",
    "cable one",
    "sparklight",
    "consolidated",
    "tds",
    "brightspeed",
    "astound",
    "google fiber",
    "ziply",
    "metronet",
)

_PRE_BLOCK_RE = re.compile(r"<pre[^>]*>(.*?)</pre>", re.IGNORECASE | re.DOTALL)
_SCORE_RE = re.compile(r'"score"\s*:\s*"?(\d+)"?', re.IGNORECASE)
_RISK_RE = re.compile(r'"risk"\s*:\s*"([^"]+)"', re.IGNORECASE)
_BLACKLIST_RE = re.compile(
    r'"is_blacklisted_external"\s*:\s*(true|false)',
    re.IGNORECASE,
)


def _parse_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            return int(float(stripped))
        except ValueError:
            return None
    return None


def _parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    return None


def _format_asn(value: Any) -> str | None:
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.upper().startswith("AS"):
        return text.upper()
    if text.isdigit():
        return f"AS{text}"
    return text


def _safe_json_dict(text: str) -> dict[str, Any] | None:
    if not text or not text.strip():
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def resolve_proxy_url(proxy: ProxySummary) -> str:
    """Resolve effective outbound proxy URL, preferring https_proxy_url over HTTP Basic."""
    https_url = (proxy.https_proxy_url or "").strip()
    if https_url:
        return https_url
    return (proxy.http_basic_url or "").strip()


def is_residential(
    info: dict[str, Any],
    strict: bool = False,
    *,
    max_risk: int = 33,
) -> bool:
    """Evaluate proxycheck.io IP metadata against Residential rules."""
    if str(info.get("proxy") or "").strip().lower() == "yes":
        return False

    raw_risk = info.get("risk", 0)
    risk = _parse_int(raw_risk)
    if risk is None or risk > max_risk:
        return False

    ip_type = info.get("type")
    provider = str(info.get("provider") or "").lower()

    if strict:
        isocode = str(info.get("isocode") or "").strip().upper()
        return ip_type in ("Residential", "Wireless") and isocode == "US" and risk <= max_risk

    if ip_type in ("Residential", "Wireless"):
        return True
    return ip_type == "Business" and any(keyword in provider for keyword in HOME_ISPS)


def _parse_scamalytics_payload(text: str) -> dict[str, Any] | None:
    if not text or not text.strip():
        return None

    direct = _safe_json_dict(text)
    if direct and ("score" in direct or "risk" in direct):
        return direct

    for match in _PRE_BLOCK_RE.finditer(text):
        candidate = html.unescape(match.group(1)).strip()
        parsed = _safe_json_dict(candidate)
        if parsed and ("score" in parsed or "risk" in parsed):
            return parsed

    score_match = _SCORE_RE.search(text)
    risk_match = _RISK_RE.search(text)
    blacklist_match = _BLACKLIST_RE.search(text)
    if score_match or risk_match:
        result: dict[str, Any] = {}
        if score_match:
            result["score"] = score_match.group(1)
        if risk_match:
            result["risk"] = risk_match.group(1)
        if blacklist_match:
            result["is_blacklisted_external"] = blacklist_match.group(1).lower() == "true"
        return result

    return None


@dataclass
class ScreeningContext:
    """Mutable evaluation context shared sequentially/concurrently across ScreeningStages."""

    proxy_url: str
    target_country: str | None = None
    run_all_diagnostics: bool = False
    resolved_ip: str | None = None
    observed_ips: list[str] = field(default_factory=list)
    outcomes: dict[str, StageOutcome] = field(default_factory=dict)

    def record_observed_ip(self, ip: str | None) -> None:
        if not ip:
            return
        cleaned = ip.strip()
        if not cleaned:
            return
        if cleaned not in self.observed_ips:
            self.observed_ips.append(cleaned)
        if self.resolved_ip is None:
            self.resolved_ip = cleaned


@runtime_checkable
class ScreeningStage(Protocol):
    """Composable screening or diagnostic stage interface."""

    name: str
    hard_gate: bool
    requires_ip: bool

    async def evaluate(
        self,
        context: ScreeningContext,
        transport: OutboundTransport,
    ) -> StageOutcome: ...


class SingleExitLockStage:
    """Verifies >=3/5 independent echo endpoints return the same Exit IP through the Proxy."""

    name = "single_exit"
    hard_gate = True
    requires_ip = False

    def __init__(
        self,
        *,
        echo_urls: Sequence[str] = ECHO_URLS,
        min_successes: int = 3,
        timeout: float = 15.0,
    ) -> None:
        self._echo_urls = tuple(echo_urls)
        self._min_successes = min_successes
        self._timeout = timeout

    async def evaluate(
        self,
        context: ScreeningContext,
        transport: OutboundTransport,
    ) -> StageOutcome:
        async def _probe(url: str) -> str | None:
            try:
                resp = await transport.request(
                    "GET",
                    url,
                    headers={"User-Agent": "curl/8.0"},
                    proxy_url=context.proxy_url,
                    timeout=self._timeout,
                )
            except TransportError:
                return None
            if resp.status_code != 200:
                return None
            for line in resp.text.splitlines():
                candidate = line.strip()
                if candidate:
                    return candidate
            return None

        results = await asyncio.gather(*(_probe(url) for url in self._echo_urls))
        succeeded_ips = [ip for ip in results if ip]
        unique_ips = list(dict.fromkeys(succeeded_ips))
        for ip in unique_ips:
            context.record_observed_ip(ip)

        total = len(self._echo_urls)
        succeeded_count = len(succeeded_ips)

        if succeeded_count < self._min_successes:
            return StageOutcome(
                stage=self.name,
                status="fail",
                reason="insufficient_probes",
                data={
                    "succeeded": succeeded_count,
                    "total": total,
                    "unique_ips": unique_ips,
                    "exit_drift": True,
                },
            )

        if len(unique_ips) > 1:
            return StageOutcome(
                stage=self.name,
                status="fail",
                reason="multi_exit",
                data={
                    "succeeded": succeeded_count,
                    "total": total,
                    "unique_ips": unique_ips,
                    "exit_drift": True,
                },
            )

        locked_ip = unique_ips[0]
        return StageOutcome(
            stage=self.name,
            status="pass",
            reason=None,
            data={
                "ip": locked_ip,
                "succeeded": succeeded_count,
                "total": total,
                "unique_ips": unique_ips,
                "exit_drift": False,
            },
        )


class IPPureStage:
    """Proxied IPPure pre-filter checking isResidential, isBroadcast, and optional country."""

    name = "ippure"
    hard_gate = True
    requires_ip = False

    def __init__(self, *, url: str = IPPURE_URL, timeout: float = 15.0) -> None:
        self._url = url
        self._timeout = timeout

    async def evaluate(
        self,
        context: ScreeningContext,
        transport: OutboundTransport,
    ) -> StageOutcome:
        try:
            resp = await transport.request(
                "GET",
                self._url,
                proxy_url=context.proxy_url,
                timeout=self._timeout,
            )
        except TransportError:
            return StageOutcome(stage=self.name, status="error", reason="unreachable")

        if resp.status_code != 200:
            return StageOutcome(
                stage=self.name,
                status="error",
                reason=f"http_{resp.status_code}",
                data={"status_code": resp.status_code},
            )

        payload = _safe_json_dict(resp.text)
        if payload is None:
            return StageOutcome(stage=self.name, status="error", reason="invalid_json")

        ip = str(payload.get("ip") or "").strip() or None
        context.record_observed_ip(ip)

        is_res = _parse_bool(payload.get("isResidential"))
        is_broadcast = _parse_bool(payload.get("isBroadcast"))
        fraud_score = _parse_int(payload.get("fraudScore"))
        country_code = str(payload.get("countryCode") or "").strip().upper() or None
        asn = _format_asn(payload.get("asn"))
        as_org = str(payload.get("asOrganization") or payload.get("org") or "").strip() or None
        city = str(payload.get("city") or "").strip() or None
        region = str(payload.get("region") or payload.get("regionName") or "").strip() or None

        stage_data: dict[str, Any] = {
            "ip": ip,
            "is_residential": is_res,
            "is_broadcast": is_broadcast,
            "fraud_score": fraud_score,
            "country_code": country_code,
            "asn": asn,
            "as_organization": as_org,
            "city": city,
            "region": region,
        }

        if is_res is not True:
            return StageOutcome(
                stage=self.name,
                status="fail",
                reason="not_residential",
                data=stage_data,
            )

        if is_broadcast is not False:
            return StageOutcome(
                stage=self.name,
                status="fail",
                reason="broadcast_ip",
                data=stage_data,
            )

        if context.target_country:
            expected_country = context.target_country.strip().upper()
            if expected_country and country_code != expected_country:
                return StageOutcome(
                    stage=self.name,
                    status="fail",
                    reason="country_mismatch",
                    data=stage_data,
                )

        return StageOutcome(stage=self.name, status="pass", reason=None, data=stage_data)


class ProxyCheckStage:
    """Direct proxycheck.io secondary Residential evaluator with graceful quota degradation."""

    name = "proxycheck"
    hard_gate = True
    requires_ip = True

    def __init__(
        self,
        *,
        api_key: str | None = None,
        max_risk: int = 33,
        base_url: str = PROXYCHECK_BASE_URL,
        timeout: float = 15.0,
    ) -> None:
        self._api_key = (api_key or "").strip() or None
        self._max_risk = max_risk
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def evaluate(
        self,
        context: ScreeningContext,
        transport: OutboundTransport,
    ) -> StageOutcome:
        ip = context.resolved_ip
        if not ip:
            return StageOutcome(stage=self.name, status="error", reason="no_exit_ip")

        url = f"{self._base_url}/{ip}?vpn=1&asn=1&risk=1"
        if self._api_key:
            url += f"&key={quote(self._api_key, safe='')}"

        try:
            resp = await transport.request(
                "GET",
                url,
                proxy_url=None,
                timeout=self._timeout,
            )
        except TransportError:
            return StageOutcome(stage=self.name, status="degraded", reason="unreachable")

        if resp.status_code == 429:
            return StageOutcome(
                stage=self.name,
                status="degraded",
                reason="rate_limited",
                data={"status_code": 429},
            )

        if resp.status_code != 200:
            return StageOutcome(
                stage=self.name,
                status="degraded",
                reason=f"http_{resp.status_code}",
                data={"status_code": resp.status_code},
            )

        payload = _safe_json_dict(resp.text)
        if payload is None:
            return StageOutcome(stage=self.name, status="degraded", reason="invalid_response")

        api_status = str(payload.get("status") or "").strip().lower()
        if api_status in ("denied", "error"):
            return StageOutcome(
                stage=self.name,
                status="degraded",
                reason=f"api_{api_status}",
            )

        info = payload.get(ip)
        if not isinstance(info, dict):
            return StageOutcome(
                stage=self.name,
                status="degraded",
                reason="missing_ip_record",
            )

        provider = str(info.get("provider") or "").strip() or None
        asn = _format_asn(info.get("asn"))
        city = str(info.get("city") or "").strip() or None
        region = str(info.get("region") or "").strip() or None
        isocode = str(info.get("isocode") or "").strip().upper() or None
        proxy_flag = str(info.get("proxy") or "").strip().lower() or None
        ip_type = str(info.get("type") or "").strip() or None
        risk = _parse_int(info.get("risk"))
        devices = info.get("devices") if isinstance(info.get("devices"), dict) else {}
        devices_address = _parse_int(devices.get("address"))
        devices_subnet = _parse_int(devices.get("subnet"))

        stage_data: dict[str, Any] = {
            "provider": provider,
            "asn": asn,
            "city": city,
            "region": region,
            "isocode": isocode,
            "proxy": proxy_flag,
            "type": ip_type,
            "risk": risk,
            "devices_address": devices_address,
            "devices_subnet": devices_subnet,
        }

        if is_residential(info, strict=False, max_risk=self._max_risk):
            return StageOutcome(stage=self.name, status="pass", reason=None, data=stage_data)

        if proxy_flag == "yes":
            fail_reason = "proxy_detected"
        elif risk is not None and risk > self._max_risk:
            fail_reason = "risk_too_high"
        else:
            fail_reason = "non_residential_type"

        return StageOutcome(
            stage=self.name,
            status="fail",
            reason=fail_reason,
            data=stage_data,
        )


class ScamalyticsStage:
    """Diagnostic-only Scamalytics enricher (never hard-fails in v1)."""

    name = "scamalytics"
    hard_gate = False
    requires_ip = True

    def __init__(self, *, base_url: str = SCAMALYTICS_BASE_URL, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def evaluate(
        self,
        context: ScreeningContext,
        transport: OutboundTransport,
    ) -> StageOutcome:
        ip = context.resolved_ip
        if not ip:
            return StageOutcome(stage=self.name, status="error", reason="no_exit_ip")

        try:
            resp = await transport.request(
                "GET",
                f"{self._base_url}/{ip}",
                headers={"User-Agent": "Mozilla/5.0 (compatible; urnetwork-reroll/0.1)"},
                proxy_url=None,
                timeout=self._timeout,
            )
        except TransportError:
            return StageOutcome(stage=self.name, status="error", reason="unreachable")

        if resp.status_code != 200:
            return StageOutcome(
                stage=self.name,
                status="error",
                reason=f"http_{resp.status_code}",
                data={"status_code": resp.status_code},
            )

        parsed = _parse_scamalytics_payload(resp.text)
        if parsed is None:
            return StageOutcome(stage=self.name, status="error", reason="parse_error")

        score = _parse_int(parsed.get("score"))
        risk = str(parsed.get("risk") or "").strip() or None
        blacklisted = _parse_bool(parsed.get("is_blacklisted_external"))

        if score is None and risk is None:
            return StageOutcome(stage=self.name, status="error", reason="parse_error")

        return StageOutcome(
            stage=self.name,
            status="info",
            reason=None,
            data={
                "score": score,
                "risk": risk,
                "is_blacklisted_external": blacklisted,
            },
        )


class RdapStage:
    """Diagnostic-only ARIN RDAP enricher with redirects enabled (never hard-fails in v1)."""

    name = "rdap"
    hard_gate = False
    requires_ip = True

    def __init__(self, *, base_url: str = RDAP_BASE_URL, timeout: float = 10.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    async def evaluate(
        self,
        context: ScreeningContext,
        transport: OutboundTransport,
    ) -> StageOutcome:
        ip = context.resolved_ip
        if not ip:
            return StageOutcome(stage=self.name, status="error", reason="no_exit_ip")

        try:
            resp = await transport.request(
                "GET",
                f"{self._base_url}/{ip}",
                proxy_url=None,
                timeout=self._timeout,
                follow_redirects=True,
            )
        except TransportError:
            return StageOutcome(stage=self.name, status="error", reason="unreachable")

        if resp.status_code != 200:
            return StageOutcome(
                stage=self.name,
                status="error",
                reason=f"http_{resp.status_code}",
                data={"status_code": resp.status_code},
            )

        payload = _safe_json_dict(resp.text)
        if payload is None:
            return StageOutcome(stage=self.name, status="error", reason="invalid_json")

        port43 = str(payload.get("port43") or "").strip() or None
        if not port43:
            return StageOutcome(stage=self.name, status="error", reason="missing_port43")

        return StageOutcome(
            stage=self.name,
            status="info",
            reason=None,
            data={
                "port43": port43,
                "name": str(payload.get("name") or "").strip() or None,
                "country": str(payload.get("country") or "").strip().upper() or None,
                "handle": str(payload.get("handle") or "").strip() or None,
            },
        )


class ScreeningPipeline:
    """Composable multi-stage Exit evaluation pipeline supporting hunt and inspect modes."""

    def __init__(
        self,
        transport: OutboundTransport,
        *,
        proxycheck_api_key: str | None = None,
        max_proxycheck_risk: int = 33,
        stages: Sequence[ScreeningStage] | None = None,
        extra_stages: Sequence[ScreeningStage] | None = None,
    ) -> None:
        self._transport = transport
        base_stages: list[ScreeningStage] = (
            list(stages)
            if stages is not None
            else [
                SingleExitLockStage(),
                IPPureStage(),
                ProxyCheckStage(api_key=proxycheck_api_key, max_risk=max_proxycheck_risk),
                ScamalyticsStage(),
                RdapStage(),
            ]
        )
        if extra_stages:
            base_stages.extend(extra_stages)
        self._stages: tuple[ScreeningStage, ...] = tuple(base_stages)

    async def evaluate(
        self,
        proxy_url: str,
        *,
        target_country: str | None = None,
        run_all_diagnostics: bool = False,
        on_stage_event: Callable[[str, str, StageOutcome | None], Awaitable[None]] | None = None,
    ) -> ExitReport:
        context = ScreeningContext(
            proxy_url=proxy_url,
            target_country=target_country,
            run_all_diagnostics=run_all_diagnostics,
        )

        proxy_stages = [s for s in self._stages if not s.requires_ip]
        ip_stages = [s for s in self._stages if s.requires_ip]

        short_circuited = False
        for stage in proxy_stages:
            if on_stage_event is not None:
                await on_stage_event(stage.name, "running", None)
            outcome = await stage.evaluate(context, self._transport)
            context.outcomes[stage.name] = outcome
            if on_stage_event is not None:
                await on_stage_event(stage.name, outcome.status, outcome)
            if (
                not run_all_diagnostics
                and stage.hard_gate
                and outcome.status not in ("pass", "degraded")
            ):
                short_circuited = True
                break

        if not short_circuited:
            if context.resolved_ip:
                if on_stage_event is not None:
                    for stage in ip_stages:
                        await on_stage_event(stage.name, "running", None)

                async def _run_ip_stage(stage: ScreeningStage) -> StageOutcome:
                    outcome = await stage.evaluate(context, self._transport)
                    if on_stage_event is not None:
                        await on_stage_event(stage.name, outcome.status, outcome)
                    return outcome

                ip_outcomes = await asyncio.gather(*(_run_ip_stage(stage) for stage in ip_stages))
                for stage, outcome in zip(ip_stages, ip_outcomes, strict=True):
                    context.outcomes[stage.name] = outcome
            elif run_all_diagnostics:
                for stage in ip_stages:
                    outcome = StageOutcome(
                        stage=stage.name,
                        status="error",
                        reason="no_exit_ip",
                    )
                    context.outcomes[stage.name] = outcome
                    if on_stage_event is not None:
                        await on_stage_event(stage.name, outcome.status, outcome)

        return self._build_report(context)

    def _build_report(self, context: ScreeningContext) -> ExitReport:
        outcomes = context.outcomes
        hard_gates = [stage for stage in self._stages if stage.hard_gate]
        passed = all(
            (stage.name in outcomes and outcomes[stage.name].status in ("pass", "degraded"))
            for stage in hard_gates
        )
        degraded = any(outcome.status == "degraded" for outcome in outcomes.values())

        single_exit = outcomes.get("single_exit")
        exit_drift = bool(single_exit is not None and single_exit.status != "pass")

        ippure_data = outcomes["ippure"].data if "ippure" in outcomes else {}
        pc_data = outcomes["proxycheck"].data if "proxycheck" in outcomes else {}
        scam_data = outcomes["scamalytics"].data if "scamalytics" in outcomes else {}
        rdap_data = outcomes["rdap"].data if "rdap" in outcomes else {}

        diagnostics = ExitDiagnostics(
            ippure_fraud_score=ippure_data.get("fraud_score"),
            ippure_is_residential=ippure_data.get("is_residential"),
            ippure_is_broadcast=ippure_data.get("is_broadcast"),
            proxycheck_type=pc_data.get("type"),
            proxycheck_proxy=pc_data.get("proxy"),
            proxycheck_risk=pc_data.get("risk"),
            proxycheck_devices_address=pc_data.get("devices_address"),
            proxycheck_devices_subnet=pc_data.get("devices_subnet"),
            scamalytics_score=scam_data.get("score"),
            scamalytics_risk=scam_data.get("risk"),
            scamalytics_blacklisted=scam_data.get("is_blacklisted_external"),
            rdap_port43=rdap_data.get("port43"),
        )

        return ExitReport(
            ip=context.resolved_ip,
            observed_ips=list(context.observed_ips),
            passed=passed,
            degraded=degraded,
            exit_drift=exit_drift,
            isp=pc_data.get("provider") or ippure_data.get("as_organization"),
            asn=pc_data.get("asn") or ippure_data.get("asn"),
            city=pc_data.get("city") or ippure_data.get("city"),
            region=pc_data.get("region") or ippure_data.get("region"),
            country_code=ippure_data.get("country_code") or pc_data.get("isocode"),
            stages=dict(outcomes),
            diagnostics=diagnostics,
        )
