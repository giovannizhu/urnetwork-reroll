"""Thin CLI entrypoint for URnetwork Residential Proxy Reroller (zero web imports)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import json
import os
import signal
import sys
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TextIO

from urnetwork_reroll.core.boundaries import Clock, OutboundTransport, SystemClock
from urnetwork_reroll.core.hunt import HuntConfig, HuntEngine
from urnetwork_reroll.core.locations import (
    ProviderLocationCatalog,
    UniformCountryLocationStrategy,
)
from urnetwork_reroll.core.models import (
    ExitReport,
    LocationOption,
    ProxySummary,
    RedeemedSession,
)
from urnetwork_reroll.core.screening import ScreeningPipeline, resolve_proxy_url
from urnetwork_reroll.core.transport_httpx import HttpxOutboundTransport
from urnetwork_reroll.core.urnetwork import URnetworkClient, URnetworkError

DEFAULT_API_BASE = "https://api.bringyour.com"
DEFAULT_COUNTRY = "US"
DEFAULT_MAX_TRIES = 15


@dataclass
class _CliOutcome:
    exit_code: int
    json_payload: dict[str, Any] | None = None
    human_error: tuple[str, str] | None = None
    cancelled_message: str | None = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="urnetwork-reroll",
        description=(
            "Roll a URnetwork free-plan Proxy until its Exit meets Residential criteria, "
            "or inspect the current Proxy non-destructively."
        ),
    )
    parser.add_argument(
        "--auth-code",
        dest="auth_code",
        default=None,
        help=(
            "URnetwork one-click Auth Code (or set URNETWORK_AUTH_CODE / URNETWORK_TOKEN). "
            "Redeemed Session is revoked upstream on exit unless --keep-session is specified."
        ),
    )
    parser.add_argument(
        "--keep-session",
        dest="keep_session",
        action="store_true",
        default=False,
        help=(
            "Keep an Auth Code Session active on exit instead of automatically "
            "revoking it upstream."
        ),
    )
    parser.add_argument(
        "--country",
        dest="country",
        default=None,
        help=(
            f"Target country ISO code or name (default: {DEFAULT_COUNTRY} for Hunt; "
            "optional filter for --check-only)."
        ),
    )
    parser.add_argument(
        "--max-tries",
        dest="max_tries",
        type=int,
        default=DEFAULT_MAX_TRIES,
        help=f"Maximum number of Rolls during a Hunt (default: {DEFAULT_MAX_TRIES}).",
    )
    parser.add_argument(
        "--check-only",
        dest="check_only",
        action="store_true",
        help="Inspect the existing Proxy non-destructively with full diagnostic metrics.",
    )
    parser.add_argument(
        "--json",
        dest="json_output",
        action="store_true",
        help="Emit machine-readable structured JSON to stdout.",
    )
    parser.add_argument(
        "--confirm-replace",
        "--yes",
        "-y",
        dest="confirm_replace",
        action="store_true",
        help="Confirm replacing an existing single Proxy when starting a Hunt.",
    )
    return parser


def _write_json(stream: TextIO, payload: dict[str, Any]) -> None:
    stream.write(json.dumps(payload, indent=2) + "\n")
    stream.flush()


def _format_diagnostics_line(report: ExitReport) -> str:
    parts: list[str] = []

    single_exit = report.stages.get("single_exit")
    if single_exit is not None:
        succeeded = single_exit.data.get("succeeded")
        total = single_exit.data.get("total")
        if succeeded is not None and total is not None:
            detail = f"{succeeded}/{total}"
            if single_exit.reason:
                detail = f"{detail}, {single_exit.reason}"
            parts.append(f"Single-Exit={single_exit.status.upper()} ({detail})")
        else:
            parts.append(f"Single-Exit={single_exit.status.upper()}")

    ippure = report.stages.get("ippure")
    if ippure is not None:
        details: list[str] = []
        if report.diagnostics.ippure_fraud_score is not None:
            details.append(f"fraudScore={report.diagnostics.ippure_fraud_score}")
        if ippure.reason:
            details.append(ippure.reason)
        suffix = f" ({', '.join(details)})" if details else ""
        parts.append(f"IPPure={ippure.status.upper()}{suffix}")

    proxycheck = report.stages.get("proxycheck")
    if proxycheck is not None:
        details = []
        if report.diagnostics.proxycheck_type:
            details.append(f"type={report.diagnostics.proxycheck_type}")
        if report.diagnostics.proxycheck_risk is not None:
            details.append(f"risk={report.diagnostics.proxycheck_risk}")
        addr = report.diagnostics.proxycheck_devices_address
        subnet = report.diagnostics.proxycheck_devices_subnet
        if addr is not None or subnet is not None:
            addr_s = "?" if addr is None else str(addr)
            subnet_s = "?" if subnet is None else str(subnet)
            details.append(f"devices={addr_s}/{subnet_s}")
        if proxycheck.reason:
            details.append(proxycheck.reason)
        suffix = f" ({', '.join(details)})" if details else ""
        parts.append(f"proxycheck={proxycheck.status.upper()}{suffix}")

    scam = report.stages.get("scamalytics")
    if scam is not None:
        details = []
        if report.diagnostics.scamalytics_score is not None:
            details.append(f"score={report.diagnostics.scamalytics_score}")
        if report.diagnostics.scamalytics_risk:
            details.append(f"risk={report.diagnostics.scamalytics_risk}")
        if report.diagnostics.scamalytics_blacklisted is not None:
            details.append(
                f"blacklisted={'yes' if report.diagnostics.scamalytics_blacklisted else 'no'}"
            )
        if scam.reason:
            details.append(scam.reason)
        suffix = f" ({', '.join(details)})" if details else ""
        parts.append(f"Scamalytics={scam.status.upper()}{suffix}")

    rdap = report.stages.get("rdap")
    if rdap is not None:
        if report.diagnostics.rdap_port43:
            parts.append(f"RDAP={rdap.status.upper()} ({report.diagnostics.rdap_port43})")
        elif rdap.reason:
            parts.append(f"RDAP={rdap.status.upper()} ({rdap.reason})")
        else:
            parts.append(f"RDAP={rdap.status.upper()}")

    return " | ".join(parts)


def _format_exit_summary(report: ExitReport) -> str:
    ip_label = report.ip or (
        ",".join(report.observed_ips) if report.observed_ips else "unknown-ip"
    )
    isp_parts: list[str] = []
    if report.isp:
        isp_parts.append(report.isp)
    if report.asn:
        isp_parts.append(f"({report.asn})")
    isp_label = " ".join(isp_parts) if isp_parts else "unknown ISP"

    loc_parts = [p for p in (report.city, report.region, report.country_code) if p]
    loc_label = ", ".join(loc_parts) if loc_parts else "unknown location"

    verdict = "Residential [PASS]" if report.passed else "Non-Residential [FAIL]"
    if report.passed and report.degraded:
        verdict = "Residential [PASS, proxycheck degraded]"
    elif report.exit_drift:
        verdict = "Exit Drift [FAIL]"

    return f"{ip_label} | {isp_label} | {loc_label} -> {verdict}"


def _print_proxy_urls(stream: TextIO, proxy: ProxySummary) -> None:
    if proxy.https_proxy_url:
        stream.write(f"HTTPS Proxy URL: {proxy.https_proxy_url}\n")
    if proxy.http_basic_url:
        stream.write(f"HTTP Basic URL:  {proxy.http_basic_url}\n")
    if proxy.curl_command:
        stream.write(f"curl check:      {proxy.curl_command}\n")
    stream.flush()


async def _resolve_country_option(
    catalog: ProviderLocationCatalog,
    query: str,
) -> LocationOption | None:
    cleaned = query.strip()
    if not cleaned:
        return None
    upper = cleaned.upper()
    lower = cleaned.lower()
    countries = await catalog.list_countries()
    for option in countries:
        if option.country_code.upper() == upper:
            return option
    for option in countries:
        if option.name.strip().lower() == lower:
            return option
    return None


async def _await_cancellable[T](
    coro: Coroutine[Any, Any, T],
    cancel_event: asyncio.Event | None,
) -> T:
    if cancel_event is None:
        return await coro
    if cancel_event.is_set():
        coro.close()
        raise asyncio.CancelledError

    work_task = asyncio.create_task(coro)
    cancel_waiter = asyncio.create_task(cancel_event.wait())
    try:
        done, _ = await asyncio.wait(
            {work_task, cancel_waiter},
            return_when=asyncio.FIRST_COMPLETED,
        )
        if work_task in done:
            return work_task.result()
        work_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await work_task
        raise asyncio.CancelledError
    finally:
        if not cancel_waiter.done():
            cancel_waiter.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cancel_waiter


def _error_outcome(
    mode: str,
    error_code: str,
    message: str,
    *,
    exit_code: int = 1,
) -> _CliOutcome:
    return _CliOutcome(
        exit_code=exit_code,
        json_payload={
            "ok": False,
            "mode": mode,
            "status": "error",
            "error_code": error_code,
            "message": message,
        },
        human_error=(error_code, message),
    )


def _cancelled_outcome(mode: str, message: str) -> _CliOutcome:
    return _CliOutcome(
        exit_code=130,
        json_payload={
            "ok": False,
            "mode": mode,
            "status": "cancelled",
            "error_code": "CANCELLED",
            "message": message,
        },
        cancelled_message=message,
    )


def _resolve_credentials(
    *,
    args: argparse.Namespace,
    environ: Mapping[str, str],
    mode: str,
    prompt_auth_code: Callable[[], str] | None,
) -> tuple[str, str] | _CliOutcome:
    """Resolve credentials: --auth-code > URNETWORK_AUTH_CODE > URNETWORK_TOKEN > prompt."""
    auth_code = (args.auth_code or "").strip() or (environ.get("URNETWORK_AUTH_CODE") or "").strip()
    token = (environ.get("URNETWORK_TOKEN") or "").strip()

    if not auth_code and not token:
        prompter = prompt_auth_code
        if prompter is None and sys.stdin.isatty():
            prompter = _default_prompt_auth_code
        if prompter is not None:
            try:
                auth_code = (prompter() or "").strip()
            except KeyboardInterrupt:
                return _cancelled_outcome(mode, "Cancelled by user.")
            except EOFError:
                auth_code = ""

    if not auth_code and not token:
        return _error_outcome(
            mode,
            "MISSING_CREDENTIALS",
            (
                "Missing credentials: provide --auth-code, URNETWORK_AUTH_CODE, "
                "or URNETWORK_TOKEN."
            ),
            exit_code=2,
        )

    return auth_code, token


async def _establish_session(
    *,
    urnetwork: URnetworkClient,
    auth_code: str,
    token: str,
    mode: str,
    cancel_event: asyncio.Event | None,
) -> tuple[str, RedeemedSession | None] | _CliOutcome:
    if not auth_code:
        return token, None
    try:
        if mode == "check":
            redeemed = await _await_cancellable(
                urnetwork.redeem_auth_code(auth_code),
                cancel_event,
            )
        else:
            redeemed = await urnetwork.redeem_auth_code(auth_code)
    except URnetworkError as exc:
        return _error_outcome(mode, exc.error_code, exc.message, exit_code=1)
    except KeyboardInterrupt:
        return _cancelled_outcome(mode, "Interrupted by user.")
    except asyncio.CancelledError:
        return _cancelled_outcome(mode, "Cancelled.")
    return redeemed.by_jwt, redeemed


async def _revoke_session_safely(
    urnetwork: URnetworkClient,
    redeemed_session: RedeemedSession,
) -> bool:
    try:
        return await asyncio.shield(
            urnetwork.revoke_session(
                redeemed_session.by_jwt,
                redeemed_session.upstream_session_id,
            )
        )
    except Exception:
        return False


def _confirm_replace_proxy(
    *,
    existing: ProxySummary,
    confirm_replace: bool,
    json_mode: bool,
    prompt_confirm: Callable[[str], bool] | None,
) -> bool:
    if confirm_replace:
        return True
    if json_mode:
        return False

    confirm_fn = prompt_confirm
    if confirm_fn is None and sys.stdin.isatty():
        confirm_fn = _default_prompt_confirm
    if confirm_fn is None:
        return False

    desc = f" ({existing.description})" if existing.description else ""
    prompt_text = (
        f"Active Proxy {existing.client_id}{desc} will be replaced "
        "by this Hunt. Continue? [y/N]: "
    )
    try:
        return bool(confirm_fn(prompt_text))
    except EOFError:
        return False


async def _run_check_only(
    *,
    args: argparse.Namespace,
    by_jwt: str,
    urnetwork: URnetworkClient,
    catalog: ProviderLocationCatalog,
    pipeline: ScreeningPipeline,
    json_mode: bool,
    out: TextIO,
) -> _CliOutcome:
    try:
        proxies = await urnetwork.list_proxies(by_jwt)
    except URnetworkError as exc:
        return _error_outcome("check", exc.error_code, exc.message, exit_code=1)

    if len(proxies) == 0:
        return _error_outcome(
            "check",
            "NO_ACTIVE_PROXY",
            "No active Proxy found on this Session.",
            exit_code=1,
        )
    if len(proxies) > 1:
        return _error_outcome(
            "check",
            "PRO_MULTI_PROXY_UNSUPPORTED",
            (
                f"Detected {len(proxies)} active Proxies (Pro subscription); "
                "multi-Proxy inspection/replacement is not supported."
            ),
            exit_code=1,
        )

    target_country: str | None = None
    if args.country:
        try:
            resolved_opt = await _resolve_country_option(catalog, args.country)
        except URnetworkError as exc:
            return _error_outcome("check", "UPSTREAM_ERROR", exc.message, exit_code=1)
        if resolved_opt is None:
            return _error_outcome(
                "check",
                "INVALID_COUNTRY",
                f"Unsupported country: {args.country}",
                exit_code=2,
            )
        target_country = resolved_opt.country_code

    proxy = proxies[0]
    proxy_url = resolve_proxy_url(proxy)
    report = await pipeline.evaluate(
        proxy_url,
        target_country=target_country,
        run_all_diagnostics=True,
    )
    if not json_mode:
        out.write(f"[Check] {_format_exit_summary(report)}\n")
        diag_line = _format_diagnostics_line(report)
        if diag_line:
            out.write(f"  Diagnostics: {diag_line}\n")
        _print_proxy_urls(out, proxy)

    return _CliOutcome(
        exit_code=0 if report.passed else 1,
        json_payload={
            "ok": report.passed,
            "mode": "check",
            "status": "residential" if report.passed else "non_residential",
            "proxy": proxy.model_dump(),
            "report": report.model_dump(),
        },
    )


async def _run_hunt(
    *,
    args: argparse.Namespace,
    by_jwt: str,
    revoke_on_success: bool,
    urnetwork: URnetworkClient,
    catalog: ProviderLocationCatalog,
    pipeline: ScreeningPipeline,
    clock: Clock,
    json_mode: bool,
    out: TextIO,
    prompt_confirm: Callable[[str], bool] | None,
    cancel_event: asyncio.Event | None,
) -> _CliOutcome:
    try:
        proxies = await urnetwork.list_proxies(by_jwt)
    except URnetworkError as exc:
        return _error_outcome("hunt", exc.error_code, exc.message, exit_code=1)

    if len(proxies) > 1:
        return _error_outcome(
            "hunt",
            "PRO_MULTI_PROXY_UNSUPPORTED",
            (
                f"Detected {len(proxies)} active Proxies (Pro subscription); "
                "automatic replacement is blocked."
            ),
            exit_code=1,
        )

    if len(proxies) == 1 and not _confirm_replace_proxy(
        existing=proxies[0],
        confirm_replace=bool(args.confirm_replace),
        json_mode=json_mode,
        prompt_confirm=prompt_confirm,
    ):
        existing = proxies[0]
        return _error_outcome(
            "hunt",
            "CONFIRM_REPLACE_REQUIRED",
            (
                f"Active Proxy ({existing.client_id}) detected. "
                "Re-run with --confirm-replace / --yes to replace it, "
                "or --check-only to inspect it non-destructively."
            ),
            exit_code=1,
        )

    country_query = args.country if args.country is not None else DEFAULT_COUNTRY
    try:
        country_opt = await _resolve_country_option(catalog, country_query)
    except URnetworkError as exc:
        return _error_outcome("hunt", exc.error_code, exc.message, exit_code=1)

    if country_opt is None:
        return _error_outcome(
            "hunt",
            "INVALID_COUNTRY",
            f"Unsupported country: {country_query}",
            exit_code=2,
        )

    strategy = UniformCountryLocationStrategy(country_opt)
    engine = HuntEngine(urnetwork=urnetwork, screening=pipeline, clock=clock)
    hunt_config = HuntConfig(
        country_code=country_opt.country_code,
        country_name=country_opt.name,
        max_rolls=args.max_tries,
        revoke_on_success=revoke_on_success,
    )
    country_meta = {
        "country_code": country_opt.country_code,
        "name": country_opt.name,
        "location_id": country_opt.location_id,
    }
    rolls_history: list[dict[str, Any]] = []
    outcome = _CliOutcome(exit_code=1)

    async for event in engine.run(
        by_jwt=by_jwt,
        location_strategy=strategy,
        config=hunt_config,
        initial_proxies=proxies,
        cancel_event=cancel_event,
    ):
        ev_type = event.event
        ev_data = event.data

        if ev_type == "hunt_started" and not json_mode:
            out.write(
                f"Starting Hunt for {country_opt.name} "
                f"({country_opt.country_code}) — max {args.max_tries} Rolls\n"
            )
            out.flush()
        elif ev_type == "roll_started" and not json_mode:
            out.write(
                f"[Roll {ev_data['roll_number']}/{ev_data['max_rolls']}] "
                f"Creating Proxy for {ev_data['location_label']}...\n"
            )
            out.flush()
        elif ev_type == "roll_progress":
            continue
        elif ev_type == "rate_limited" and not json_mode:
            out.write(
                f"[Roll {ev_data['roll_number']}] Rate limited by URnetwork: "
                f"cooling down for {ev_data['cooldown_seconds']}s...\n"
            )
            out.flush()
        elif ev_type == "roll_result":
            rolls_history.append(ev_data)
            if not json_mode:
                roll_no = ev_data["roll_number"]
                max_r = ev_data["max_rolls"]
                if ev_data.get("report"):
                    rep = ExitReport.model_validate(ev_data["report"])
                    out.write(f"[Roll {roll_no}/{max_r}] {_format_exit_summary(rep)}\n")
                    diag_line = _format_diagnostics_line(rep)
                    if diag_line:
                        out.write(f"  Diagnostics: {diag_line}\n")
                else:
                    err_msg = ev_data.get("error") or "Roll failed."
                    out.write(f"[Roll {roll_no}/{max_r}] Error: {err_msg}\n")
                out.flush()
        elif ev_type == "hunt_succeeded":
            winning_proxy = ProxySummary.model_validate(ev_data["proxy"])
            winning_report = ExitReport.model_validate(ev_data["report"])
            if not json_mode:
                out.write(f"Residential Exit found on Roll {ev_data['roll_number']}!\n")
                _print_proxy_urls(out, winning_proxy)
            outcome = _CliOutcome(
                exit_code=0,
                json_payload={
                    "ok": True,
                    "mode": "hunt",
                    "status": "succeeded",
                    "country": country_meta,
                    "max_tries": args.max_tries,
                    "rolls_attempted": ev_data["roll_number"],
                    "proxy": winning_proxy.model_dump(),
                    "report": winning_report.model_dump(),
                    "rolls": rolls_history,
                },
            )
        elif ev_type == "hunt_exhausted":
            attempted = ev_data["rolls_attempted"]
            msg = (
                f"No Residential Exit found within {ev_data['max_rolls']} Rolls "
                f"({attempted} completed)."
            )
            outcome = _CliOutcome(
                exit_code=1,
                json_payload={
                    "ok": False,
                    "mode": "hunt",
                    "status": "exhausted",
                    "error_code": "HUNT_EXHAUSTED",
                    "message": msg,
                    "country": country_meta,
                    "max_tries": args.max_tries,
                    "rolls_attempted": attempted,
                    "rolls": rolls_history,
                },
                human_error=("HUNT_EXHAUSTED", msg),
            )
        elif ev_type == "hunt_cancelled":
            attempted = ev_data["rolls_attempted"]
            cancelled_msg = f"Hunt cancelled after {attempted} Rolls."
            outcome = _CliOutcome(
                exit_code=130,
                json_payload={
                    "ok": False,
                    "mode": "hunt",
                    "status": "cancelled",
                    "error_code": "HUNT_CANCELLED",
                    "message": cancelled_msg,
                    "country": country_meta,
                    "max_tries": args.max_tries,
                    "rolls_attempted": attempted,
                    "rolls": rolls_history,
                },
                cancelled_message=cancelled_msg,
            )
        elif ev_type == "hunt_error":
            err_code = str(ev_data.get("error_code") or "HUNT_ERROR")
            err_msg = str(ev_data.get("message") or "Hunt failed.")
            outcome = _CliOutcome(
                exit_code=1,
                json_payload={
                    "ok": False,
                    "mode": "hunt",
                    "status": "error",
                    "error_code": err_code,
                    "message": err_msg,
                    "country": country_meta,
                    "max_tries": args.max_tries,
                    "rolls": rolls_history,
                },
                human_error=(err_code, err_msg),
            )

    return outcome


def _render_outcome(
    *,
    outcome: _CliOutcome,
    mode: str,
    json_mode: bool,
    session_revoked: bool,
    out: TextIO,
    err: TextIO,
) -> None:
    if json_mode:
        payload = (
            dict(outcome.json_payload)
            if outcome.json_payload is not None
            else {
                "ok": False,
                "mode": mode,
                "status": "error",
                "error_code": "INTERNAL_ERROR",
                "message": "Unexpected CLI termination.",
            }
        )
        payload["session_revoked"] = session_revoked
        _write_json(out, payload)
        return

    if outcome.cancelled_message is not None:
        err.write(f"{outcome.cancelled_message}\n")
        err.flush()
    elif outcome.human_error is not None:
        err.write(f"Error [{outcome.human_error[0]}]: {outcome.human_error[1]}\n")
        err.flush()


async def run_cli_async(
    argv: Sequence[str] | None = None,
    *,
    transport: OutboundTransport | None = None,
    clock: Clock | None = None,
    env: Mapping[str, str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    prompt_auth_code: Callable[[], str] | None = None,
    prompt_confirm: Callable[[str], bool] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> int:
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    environ = env if env is not None else os.environ

    parser = build_parser()
    try:
        args = parser.parse_args(list(argv) if argv is not None else None)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    mode = "check" if args.check_only else "hunt"
    json_mode = bool(args.json_output)

    if not args.check_only and args.max_tries < 1:
        outcome = _error_outcome(
            mode,
            "INVALID_MAX_TRIES",
            "--max-tries must be an integer >= 1.",
            exit_code=2,
        )
        _render_outcome(
            outcome=outcome,
            mode=mode,
            json_mode=json_mode,
            session_revoked=False,
            out=out,
            err=err,
        )
        return outcome.exit_code

    active_transport = transport if transport is not None else HttpxOutboundTransport()
    active_clock = clock if clock is not None else SystemClock()
    api_base = (environ.get("URNETWORK_API_BASE") or DEFAULT_API_BASE).strip().rstrip("/")
    proxycheck_api_key = (environ.get("PROXYCHECK_API_KEY") or "").strip() or None
    urnetwork = URnetworkClient(transport=active_transport, base_url=api_base)
    catalog = ProviderLocationCatalog(urnetwork=urnetwork, clock=active_clock)

    creds = _resolve_credentials(
        args=args,
        environ=environ,
        mode=mode,
        prompt_auth_code=prompt_auth_code,
    )
    if isinstance(creds, _CliOutcome):
        _render_outcome(
            outcome=creds,
            mode=mode,
            json_mode=json_mode,
            session_revoked=False,
            out=out,
            err=err,
        )
        return creds.exit_code

    auth_code, token = creds
    session_result = await _establish_session(
        urnetwork=urnetwork,
        auth_code=auth_code,
        token=token,
        mode=mode,
        cancel_event=cancel_event,
    )
    if isinstance(session_result, _CliOutcome):
        _render_outcome(
            outcome=session_result,
            mode=mode,
            json_mode=json_mode,
            session_revoked=False,
            out=out,
            err=err,
        )
        return session_result.exit_code

    by_jwt, redeemed_session = session_result
    should_revoke_on_exit = redeemed_session is not None and not args.keep_session
    session_revoked = False
    outcome = _CliOutcome(exit_code=1)

    try:
        pipeline = ScreeningPipeline(
            transport=active_transport,
            proxycheck_api_key=proxycheck_api_key,
        )
        if args.check_only:
            outcome = await _await_cancellable(
                _run_check_only(
                    args=args,
                    by_jwt=by_jwt,
                    urnetwork=urnetwork,
                    catalog=catalog,
                    pipeline=pipeline,
                    json_mode=json_mode,
                    out=out,
                ),
                cancel_event,
            )
        else:
            outcome = await _run_hunt(
                args=args,
                by_jwt=by_jwt,
                revoke_on_success=should_revoke_on_exit,
                urnetwork=urnetwork,
                catalog=catalog,
                pipeline=pipeline,
                clock=active_clock,
                json_mode=json_mode,
                out=out,
                prompt_confirm=prompt_confirm,
                cancel_event=cancel_event,
            )
    except KeyboardInterrupt:
        outcome = _cancelled_outcome(mode, "Interrupted by user.")
    except asyncio.CancelledError:
        outcome = _cancelled_outcome(mode, "Cancelled.")
    finally:
        if should_revoke_on_exit and redeemed_session is not None:
            session_revoked = await _revoke_session_safely(urnetwork, redeemed_session)

    _render_outcome(
        outcome=outcome,
        mode=mode,
        json_mode=json_mode,
        session_revoked=session_revoked,
        out=out,
        err=err,
    )
    return outcome.exit_code


def _default_prompt_auth_code() -> str:
    return getpass.getpass("URnetwork Auth Code: ").strip()


def _default_prompt_confirm(prompt_text: str) -> bool:
    answer = input(prompt_text).strip().lower()
    return answer in {"y", "yes"}


def run_cli(
    argv: Sequence[str] | None = None,
    *,
    transport: OutboundTransport | None = None,
    clock: Clock | None = None,
    env: Mapping[str, str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    prompt_auth_code: Callable[[], str] | None = None,
    prompt_confirm: Callable[[str], bool] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> int:
    async def _runner() -> int:
        active_cancel = cancel_event if cancel_event is not None else asyncio.Event()
        loop = asyncio.get_running_loop()
        cli_task = asyncio.create_task(
            run_cli_async(
                argv,
                transport=transport,
                clock=clock,
                env=env,
                stdout=stdout,
                stderr=stderr,
                prompt_auth_code=prompt_auth_code,
                prompt_confirm=prompt_confirm,
                cancel_event=active_cancel,
            )
        )

        def _handle_sigint() -> None:
            if not active_cancel.is_set():
                active_cancel.set()
            elif not cli_task.done():
                cli_task.cancel()

        installed_sigint = False
        try:
            loop.add_signal_handler(signal.SIGINT, _handle_sigint)
            installed_sigint = True
        except (NotImplementedError, RuntimeError, ValueError):
            pass
        try:
            return await cli_task
        except asyncio.CancelledError:
            return 130
        finally:
            if installed_sigint:
                try:
                    loop.remove_signal_handler(signal.SIGINT)
                except (NotImplementedError, RuntimeError, ValueError):
                    pass

    try:
        return asyncio.run(_runner())
    except KeyboardInterrupt:
        return 130


def main(argv: Sequence[str] | None = None) -> int:
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
