"""High-seam integration tests for Ticket #6: Shared-Engine CLI."""

from __future__ import annotations

import ast
import asyncio
import io
import json
import os
import signal
from pathlib import Path
from typing import Any

import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport, RecordedRequest
from urnetwork_reroll.cli.main import run_cli, run_cli_async
from urnetwork_reroll.core.boundaries import HttpResponse
from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL
from urnetwork_reroll.core.urnetwork import SINGLE_EXIT_PROFILE

API_BASE = "https://api.bringyour.com"
FAKE_TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.cli-secret-token.sig"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.cli-redeemed-jwt.sig"
FAKE_AUTH_CODE = "UR-CLI-AUTH-CODE-777"
FAKE_SESSION_ID = "66666666-7777-4888-9999-aaaaaaaaaaaa"
US_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e747c"
DE_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e0002"
CLEAN_IP = "73.88.14.21"
DC_IP = "185.220.101.5"


def _make_proxy_entry(
    client_id: str,
    *,
    description: str = "HTTPS proxy · United States",
    auth_token: str = "tokCli1",
    proxy_host: str = "us.proxy.ur.io",
    https_port: int = 443,
    http_port: int = 7172,
) -> dict[str, Any]:
    return {
        "client_id": client_id,
        "description": description,
        "device_spec": "resident proxy",
        "create_time": "2026-12-18T12:30:00Z",
        "proxy_client": {
            "client_id": client_id,
            "proxy_id": f"proxy-{client_id}",
            "https_proxy_url": f"https://{auth_token.lower()}.{proxy_host}:{https_port}",
            "auth_token": auth_token,
            "proxy_host": proxy_host,
            "http_proxy_port": http_port,
            "https_proxy_port": https_port,
            "create_time": "2026-12-18T12:30:00Z",
        },
    }


def _stub_exit_endpoints(
    transport: FakeOutboundTransport,
    *,
    ip: str = CLEAN_IP,
    echo_ips: list[str] | None = None,
    ippure_payload: dict[str, Any] | None = None,
    proxycheck_payload: dict[str, Any] | None = None,
    proxycheck_status: int = 200,
    proxycheck_key: str | None = None,
    scamalytics_html: str | None = None,
    rdap_payload: dict[str, Any] | None = None,
) -> None:
    ips = echo_ips if echo_ips is not None else [ip] * len(ECHO_URLS)
    for url, value in zip(ECHO_URLS, ips, strict=True):
        transport.set_handler(
            "GET",
            url,
            lambda _req, v=value: HttpResponse(status_code=200, text=f"{v}\n"),
        )

    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        ippure_payload
        if ippure_payload is not None
        else {
            "ip": ip,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": 12,
            "countryCode": "US",
            "asn": 20115,
            "asOrganization": "Charter Communications",
            "city": "Austin",
            "region": "Texas",
        },
    )

    pc_url = f"https://proxycheck.io/v2/{ip}?vpn=1&asn=1&risk=1"
    if proxycheck_key:
        pc_url += f"&key={proxycheck_key}"
    transport.set_json_handler(
        "GET",
        pc_url,
        proxycheck_payload
        if proxycheck_payload is not None
        else {
            "status": "ok",
            ip: {
                "provider": "Charter Communications",
                "asn": "AS20115",
                "city": "Austin",
                "region": "Texas",
                "isocode": "US",
                "proxy": "no",
                "type": "Residential",
                "risk": 0,
                "devices": {"address": 1, "subnet": 9},
            },
        },
        status_code=proxycheck_status,
    )

    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{ip}",
        lambda _req: HttpResponse(
            status_code=200,
            text=scamalytics_html
            if scamalytics_html is not None
            else (
                '<html><pre>{"score":"4","risk":"low",'
                '"is_blacklisted_external":false}</pre></html>'
            ),
        ),
    )

    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{ip}",
        rdap_payload
        if rdap_payload is not None
        else {"port43": "whois.arin.net", "name": "CHARTER-NET", "country": "US"},
    )


def test_cli_modules_have_zero_web_imports() -> None:
    cli_dir = Path(__file__).resolve().parents[2] / "src" / "urnetwork_reroll" / "cli"
    py_files = list(cli_dir.glob("*.py"))
    assert py_files, "Expected CLI Python files under src/urnetwork_reroll/cli/"

    forbidden = {"fastapi", "starlette", "uvicorn"}
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root_mod = alias.name.split(".")[0]
                    assert root_mod not in forbidden, f"{py_file.name} imports {alias.name}"
                    assert not alias.name.startswith("urnetwork_reroll.web")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                assert root_mod not in forbidden, f"{py_file.name} imports {node.module}"
                assert not node.module.startswith("urnetwork_reroll.web")


@pytest.mark.asyncio
async def test_check_only_with_urnetwork_token_prints_all_diagnostics_and_does_not_revoke() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-1")]},
    )
    _stub_exit_endpoints(transport, ip=CLEAN_IP)

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli_async(
        ["--check-only"],
        transport=transport,
        clock=clock,
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 0
    out = stdout.getvalue()
    assert CLEAN_IP in out
    assert "Charter Communications" in out
    assert "https://tokcli1.us.proxy.ur.io:443" in out
    assert "http://tokCli1:@us.proxy.ur.io:7172" in out
    # All diagnostic badges surfaced: Single-Exit Lock, IPPure fraudScore,
    # proxycheck devices, Scamalytics, RDAP port43
    assert "Single-Exit" in out
    assert "fraudScore=12" in out
    assert "1/9" in out
    assert "Scamalytics" in out and "score=4" in out
    assert "whois.arin.net" in out

    # Non-destructive: no remove-client, no auth-client, no revoke-session for URNETWORK_TOKEN
    assert transport.requests_for("POST", f"{API_BASE}/network/remove-client") == []
    assert transport.requests_for("POST", f"{API_BASE}/network/auth-client") == []
    assert transport.requests_for("POST", f"{API_BASE}/network/revoke-session") == []
    assert FAKE_TOKEN not in out
    assert FAKE_TOKEN not in stderr.getvalue()


@pytest.mark.asyncio
async def test_check_only_json_non_residential_runs_all_diagnostics_and_exits_nonzero() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-dc")]},
    )
    _stub_exit_endpoints(
        transport,
        ip=DC_IP,
        ippure_payload={
            "ip": DC_IP,
            "isResidential": False,
            "isBroadcast": True,
            "fraudScore": 88,
            "countryCode": "US",
            "asn": 9009,
            "asOrganization": "M247 Europe",
        },
        proxycheck_payload={
            "status": "ok",
            DC_IP: {
                "provider": "M247 Europe",
                "asn": "AS9009",
                "city": "Miami",
                "region": "Florida",
                "isocode": "US",
                "proxy": "yes",
                "type": "Hosting",
                "risk": 75,
                "devices": {"address": 42, "subnet": 500},
            },
        },
        scamalytics_html=(
            '<pre>{"score":"90","risk":"very high",'
            '"is_blacklisted_external":true}</pre>'
        ),
        rdap_payload={"port43": "whois.ripe.net", "name": "M247-EU", "country": "RO"},
    )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli_async(
        ["--check-only", "--json"],
        transport=transport,
        clock=clock,
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 1
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["mode"] == "check"
    assert payload["status"] == "non_residential"
    assert payload["session_revoked"] is False
    assert payload["proxy"]["client_id"] == "cid-dc"
    assert payload["report"]["passed"] is False
    assert payload["report"]["ip"] == DC_IP
    # Full diagnostics ran even though IPPure failed (run_all_diagnostics=True)
    assert set(payload["report"]["stages"].keys()) == {
        "single_exit",
        "ippure",
        "proxycheck",
        "scamalytics",
        "rdap",
    }
    assert payload["report"]["diagnostics"]["ippure_fraud_score"] == 88
    assert payload["report"]["diagnostics"]["scamalytics_score"] == 90
    assert payload["report"]["diagnostics"]["rdap_port43"] == "whois.ripe.net"
    assert payload["report"]["diagnostics"]["proxycheck_devices_address"] == 42
    assert payload["report"]["diagnostics"]["proxycheck_devices_subnet"] == 500
    assert FAKE_TOKEN not in stdout.getvalue()


@pytest.mark.asyncio
async def test_check_only_handles_zero_proxies_and_pro_multi_proxy_safely() -> None:
    # 0 Proxies
    t0 = FakeOutboundTransport()
    t0.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": []})
    out0 = io.StringIO()
    code0 = await run_cli_async(
        ["--check-only", "--json"],
        transport=t0,
        clock=FakeClock(),
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=out0,
        stderr=io.StringIO(),
    )
    assert code0 == 1
    p0 = json.loads(out0.getvalue())
    assert p0["ok"] is False
    assert p0["error_code"] == "NO_ACTIVE_PROXY"

    # >1 Proxies (Pro subscription)
    t2 = FakeOutboundTransport()
    t2.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-a"), _make_proxy_entry("cid-b")]},
    )
    out2 = io.StringIO()
    code2 = await run_cli_async(
        ["--check-only", "--json"],
        transport=t2,
        clock=FakeClock(),
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=out2,
        stderr=io.StringIO(),
    )
    assert code2 == 1
    p2 = json.loads(out2.getvalue())
    assert p2["ok"] is False
    assert p2["error_code"] == "PRO_MULTI_PROXY_UNSUPPORTED"
    assert t2.requests_for("POST", f"{API_BASE}/network/remove-client") == []


def _stub_auth_code_login(
    transport: FakeOutboundTransport,
    *,
    by_jwt: str = FAKE_JWT,
    session_id: str = FAKE_SESSION_ID,
) -> None:
    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": by_jwt})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": session_id,
            "sessions": [{"session_id": session_id, "current": True}],
        },
    )
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})


@pytest.mark.asyncio
async def test_auth_code_flag_redeems_checks_passes_proxycheck_key_and_always_revokes(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_pc_key = "pc-super-secret-key-999"
    transport = FakeOutboundTransport()
    _stub_auth_code_login(transport)
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-auth")]},
    )
    _stub_exit_endpoints(transport, ip=CLEAN_IP, proxycheck_key=secret_pc_key)

    stdout = io.StringIO()
    stderr = io.StringIO()
    with caplog.at_level("DEBUG"):
        exit_code = await run_cli_async(
            ["--auth-code", FAKE_AUTH_CODE, "--check-only", "--json"],
            transport=transport,
            clock=FakeClock(),
            env={"PROXYCHECK_API_KEY": secret_pc_key},
            stdout=stdout,
            stderr=stderr,
        )

    assert exit_code == 0
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is True
    assert payload["session_revoked"] is True

    # Auth Code redeemed & Session revoked upstream with session_id + operation_id
    login_reqs = transport.requests_for("POST", f"{API_BASE}/auth/code-login")
    assert len(login_reqs) == 1
    assert login_reqs[0].json_body["auth_code"] == FAKE_AUTH_CODE
    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_SESSION_ID
    assert revoke_reqs[0].json_body["operation_id"]

    # PROXYCHECK_API_KEY forwarded to proxycheck.io outbound request
    pc_reqs = [r for r in transport.requests if r.url.startswith("https://proxycheck.io/v2/")]
    assert len(pc_reqs) == 1
    assert f"key={secret_pc_key}" in pc_reqs[0].url

    # Zero secret leakage across stdout, stderr, and logs
    combined = stdout.getvalue() + stderr.getvalue() + caplog.text
    for secret in (FAKE_AUTH_CODE, FAKE_JWT, secret_pc_key):
        assert secret not in combined


@pytest.mark.asyncio
async def test_auth_code_env_revokes_session_even_on_upstream_error() -> None:
    transport = FakeOutboundTransport()
    _stub_auth_code_login(transport)
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"error": {"message": "upstream failure"}},
        status_code=500,
    )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli_async(
        ["--check-only", "--json"],
        transport=transport,
        clock=FakeClock(),
        env={"URNETWORK_AUTH_CODE": FAKE_AUTH_CODE},
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 1
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["error_code"] == "UPSTREAM_ERROR"
    assert payload["session_revoked"] is True
    assert len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1
    assert FAKE_AUTH_CODE not in stdout.getvalue() + stderr.getvalue()
    assert FAKE_JWT not in stdout.getvalue() + stderr.getvalue()


@pytest.mark.asyncio
async def test_auth_code_interactive_prompt_revokes_session_on_keyboard_interrupt() -> None:
    transport = FakeOutboundTransport()
    _stub_auth_code_login(transport)

    def _interrupt(_req: Any) -> HttpResponse:
        raise KeyboardInterrupt()

    transport.set_handler("GET", f"{API_BASE}/network/proxies", _interrupt)

    prompt_calls = 0

    def _prompt() -> str:
        nonlocal prompt_calls
        prompt_calls += 1
        return FAKE_AUTH_CODE

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli_async(
        ["--check-only"],
        transport=transport,
        clock=FakeClock(),
        env={},
        stdout=stdout,
        stderr=stderr,
        prompt_auth_code=_prompt,
    )

    assert prompt_calls == 1
    assert exit_code == 130
    assert len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1
    assert FAKE_AUTH_CODE not in stdout.getvalue() + stderr.getvalue()
    assert FAKE_JWT not in stdout.getvalue() + stderr.getvalue()


def _stub_provider_locations(transport: FakeOutboundTransport) -> None:
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/provider-locations",
        {
            "locations": [
                {
                    "location_id": US_LOCATION_ID,
                    "location_type": "country",
                    "name": "United States",
                    "country_code": "us",
                    "provider_count": 55,
                    "stable": True,
                },
                {
                    "location_id": DE_LOCATION_ID,
                    "location_type": "country",
                    "name": "Germany",
                    "country_code": "de",
                    "provider_count": 21,
                    "stable": True,
                },
            ]
        },
    )


async def _drive_clock_until_done(
    task: asyncio.Task[int],
    clock: FakeClock,
    *,
    step: float = 65.0,
    max_steps: int = 20,
) -> int:
    for _ in range(max_steps):
        await asyncio.sleep(0)
        if task.done():
            return await task
        await clock.advance(step)
    return await task


@pytest.mark.asyncio
async def test_hunt_by_country_name_handles_rate_limit_short_circuit_and_prints_urls() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_auth_code_login(transport)
    _stub_provider_locations(transport)

    # Start with 0 Proxies -> no replacement prompt needed.
    # Roll 1 creates cid-de-1 (non-residential DC IP), Roll 2 hits 5/min rate limit,
    # then after 65s cooldown creates cid-de-2 (clean German Residential IP).
    de_clean_ip = "91.64.22.18"
    proxies_state: list[dict[str, Any]] = []
    create_calls = 0

    def _handle_list(_req: RecordedRequest) -> HttpResponse:
        return HttpResponse(status_code=200, text=json.dumps({"clients": list(proxies_state)}))

    def _handle_remove(req: RecordedRequest) -> HttpResponse:
        cid = req.json_body["client_id"]
        proxies_state[:] = [p for p in proxies_state if p["client_id"] != cid]
        return HttpResponse(status_code=200, text="{}")

    def _handle_create(req: RecordedRequest) -> HttpResponse:
        nonlocal create_calls
        create_calls += 1
        assert req.json_body["proxy_config"]["initial_device_state"]["performance_profile"] == (
            SINGLE_EXIT_PROFILE
        )
        assert req.json_body["proxy_config"]["initial_device_state"]["location"][
            "connect_location_id"
        ]["location_id"] == DE_LOCATION_ID

        if create_calls == 1:
            entry = _make_proxy_entry(
                "cid-de-1",
                description="HTTPS proxy · Germany",
                auth_token="tokDe1",
                proxy_host="de.proxy.ur.io",
            )
            proxies_state[:] = [entry]
            return HttpResponse(status_code=200, text=json.dumps({"client_id": "cid-de-1"}))
        if create_calls == 2:
            return HttpResponse(
                status_code=200,
                text=json.dumps({"error": {"message": "too many clients created in a minute"}}),
            )
        entry = _make_proxy_entry(
            "cid-de-2",
            description="HTTPS proxy · Germany",
            auth_token="tokDe2",
            proxy_host="de.proxy.ur.io",
        )
        proxies_state[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": "cid-de-2"}))

    transport.set_handler("GET", f"{API_BASE}/network/proxies", _handle_list)
    transport.set_handler("POST", f"{API_BASE}/network/remove-client", _handle_remove)
    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)

    def _echo_handler(req: RecordedRequest) -> HttpResponse:
        ip = DC_IP if req.proxy_url and "tokde1" in req.proxy_url else de_clean_ip
        return HttpResponse(status_code=200, text=f"{ip}\n")

    for url in ECHO_URLS:
        transport.set_handler("GET", url, _echo_handler)

    def _ippure_handler(req: RecordedRequest) -> HttpResponse:
        if req.proxy_url and "tokde1" in req.proxy_url:
            return HttpResponse(
                status_code=200,
                text=json.dumps(
                    {
                        "ip": DC_IP,
                        "isResidential": False,
                        "isBroadcast": False,
                        "fraudScore": 77,
                        "countryCode": "DE",
                        "asOrganization": "Hetzner Online",
                    }
                ),
            )
        return HttpResponse(
            status_code=200,
            text=json.dumps(
                {
                    "ip": de_clean_ip,
                    "isResidential": True,
                    "isBroadcast": False,
                    "fraudScore": 6,
                    "countryCode": "DE",
                    "asn": 3320,
                    "asOrganization": "Deutsche Telekom AG",
                    "city": "Berlin",
                    "region": "Berlin",
                }
            ),
        )

    transport.set_handler("GET", IPPURE_URL, _ippure_handler)
    transport.set_json_handler(
        "GET",
        f"https://proxycheck.io/v2/{de_clean_ip}?vpn=1&asn=1&risk=1",
        {
            "status": "ok",
            de_clean_ip: {
                "provider": "Deutsche Telekom AG",
                "asn": "AS3320",
                "city": "Berlin",
                "region": "Berlin",
                "isocode": "DE",
                "proxy": "no",
                "type": "Residential",
                "risk": 2,
                "devices": {"address": 0, "subnet": 4},
            },
        },
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{de_clean_ip}",
        lambda _req: HttpResponse(
            status_code=200,
            text='<pre>{"score":"3","risk":"low","is_blacklisted_external":false}</pre>',
        ),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{de_clean_ip}",
        {"port43": "whois.ripe.net", "name": "DTAG-DIAL", "country": "DE"},
    )

    stdout = io.StringIO()
    stderr = io.StringIO()
    task = asyncio.create_task(
        run_cli_async(
            ["--auth-code", FAKE_AUTH_CODE, "--country", "Germany", "--max-tries", "5"],
            transport=transport,
            clock=clock,
            env={},
            stdout=stdout,
            stderr=stderr,
        )
    )
    exit_code = await _drive_clock_until_done(task, clock)

    assert exit_code == 0
    out = stdout.getvalue()
    assert "Germany" in out
    assert "65s" in out
    assert de_clean_ip in out
    assert "Deutsche Telekom AG" in out
    assert "https://tokde2.de.proxy.ur.io:443" in out
    assert "http://tokDe2:@de.proxy.ur.io:7172" in out
    assert "fraudScore=6" in out
    assert "whois.ripe.net" in out
    # IPPure short-circuited Roll 1 -> proxycheck.io was NEVER called for DC_IP
    assert [r for r in transport.requests if DC_IP in r.url] == []
    # Clock slept 65s for rate limit + 6s warmup per roll
    assert 65 in clock.sleep_calls
    assert 6.0 in clock.sleep_calls
    # Ephemeral Auth Code session revoked cleanly
    assert len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1
    assert FAKE_AUTH_CODE not in out + stderr.getvalue()
    assert FAKE_JWT not in out + stderr.getvalue()


@pytest.mark.asyncio
async def test_hunt_exhausted_json_exits_nonzero_and_revokes_auth_code_session() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_auth_code_login(transport)
    _stub_provider_locations(transport)

    proxies_state: list[dict[str, Any]] = []
    roll_idx = 0

    def _handle_list(_req: RecordedRequest) -> HttpResponse:
        return HttpResponse(status_code=200, text=json.dumps({"clients": list(proxies_state)}))

    def _handle_remove(req: RecordedRequest) -> HttpResponse:
        cid = req.json_body["client_id"]
        proxies_state[:] = [p for p in proxies_state if p["client_id"] != cid]
        return HttpResponse(status_code=200, text="{}")

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        nonlocal roll_idx
        roll_idx += 1
        cid = f"cid-dc-{roll_idx}"
        proxies_state[:] = [_make_proxy_entry(cid, auth_token=f"tokDc{roll_idx}")]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": cid}))

    transport.set_handler("GET", f"{API_BASE}/network/proxies", _handle_list)
    transport.set_handler("POST", f"{API_BASE}/network/remove-client", _handle_remove)
    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    _stub_exit_endpoints(
        transport,
        ip=DC_IP,
        ippure_payload={
            "ip": DC_IP,
            "isResidential": False,
            "isBroadcast": False,
            "fraudScore": 91,
            "countryCode": "US",
            "asOrganization": "Datacenter Corp",
        },
    )

    stdout = io.StringIO()
    stderr = io.StringIO()
    task = asyncio.create_task(
        run_cli_async(
            ["--auth-code", FAKE_AUTH_CODE, "--max-tries", "2", "--json"],
            transport=transport,
            clock=clock,
            env={},
            stdout=stdout,
            stderr=stderr,
        )
    )
    exit_code = await _drive_clock_until_done(task, clock, step=6.0)

    assert exit_code == 1
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["mode"] == "hunt"
    assert payload["status"] == "exhausted"
    assert payload["error_code"] == "HUNT_EXHAUSTED"
    assert payload["max_tries"] == 2
    assert payload["rolls_attempted"] == 2
    assert len(payload["rolls"]) == 2
    assert payload["session_revoked"] is True
    assert len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1
    assert FAKE_AUTH_CODE not in stdout.getvalue()
    assert FAKE_JWT not in stdout.getvalue()


@pytest.mark.asyncio
async def test_hunt_cancel_during_rate_limit_exits_130_and_revokes_session() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_auth_code_login(transport)
    _stub_provider_locations(transport)

    transport.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": []})
    transport.set_json_handler(
        "POST",
        f"{API_BASE}/network/auth-client",
        {"error": {"message": "too many clients created in a minute"}},
    )

    cancel_event = asyncio.Event()
    stdout = io.StringIO()
    stderr = io.StringIO()
    task = asyncio.create_task(
        run_cli_async(
            ["--auth-code", FAKE_AUTH_CODE, "--max-tries", "3", "--json"],
            transport=transport,
            clock=clock,
            env={},
            stdout=stdout,
            stderr=stderr,
            cancel_event=cancel_event,
        )
    )

    for _ in range(5):
        await asyncio.sleep(0)
    assert 65 in clock.sleep_calls
    cancel_event.set()
    exit_code = await task

    assert exit_code == 130
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["status"] == "cancelled"
    assert payload["session_revoked"] is True
    assert len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1


@pytest.mark.asyncio
async def test_hunt_single_proxy_confirmation_and_confirm_flags() -> None:
    # Case 1: 1 existing Proxy without --confirm-replace / --yes (--json) -> refused
    t_refuse = FakeOutboundTransport()
    t_refuse.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-existing")]},
    )
    out_refuse = io.StringIO()
    code_refuse = await run_cli_async(
        ["--json"],
        transport=t_refuse,
        clock=FakeClock(),
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=out_refuse,
        stderr=io.StringIO(),
    )
    assert code_refuse == 1
    p_refuse = json.loads(out_refuse.getvalue())
    assert p_refuse["ok"] is False
    assert p_refuse["error_code"] == "CONFIRM_REPLACE_REQUIRED"
    assert t_refuse.requests_for("POST", f"{API_BASE}/network/remove-client") == []
    assert t_refuse.requests_for("POST", f"{API_BASE}/network/auth-client") == []

    # Case 2: Interactive confirmation declined -> refused non-destructively
    t_decline = FakeOutboundTransport()
    t_decline.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-existing")]},
    )
    prompted_messages: list[str] = []

    def _decline(prompt_text: str) -> bool:
        prompted_messages.append(prompt_text)
        return False

    code_decline = await run_cli_async(
        [],
        transport=t_decline,
        clock=FakeClock(),
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        prompt_confirm=_decline,
    )
    assert code_decline == 1
    assert len(prompted_messages) == 1
    assert "cid-existing" in prompted_messages[0]
    assert t_decline.requests_for("POST", f"{API_BASE}/network/remove-client") == []

    # Case 3: With --yes -> replaces existing Proxy and succeeds with valid --json schema
    t_yes = FakeOutboundTransport()
    clock_yes = FakeClock()
    _stub_provider_locations(t_yes)
    proxies_state = [_make_proxy_entry("cid-old")]

    def _list(_req: RecordedRequest) -> HttpResponse:
        return HttpResponse(status_code=200, text=json.dumps({"clients": list(proxies_state)}))

    def _remove(req: RecordedRequest) -> HttpResponse:
        cid = req.json_body["client_id"]
        proxies_state[:] = [p for p in proxies_state if p["client_id"] != cid]
        return HttpResponse(status_code=200, text="{}")

    def _create(_req: RecordedRequest) -> HttpResponse:
        entry = _make_proxy_entry("cid-new", auth_token="tokNew1")
        proxies_state[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": "cid-new"}))

    t_yes.set_handler("GET", f"{API_BASE}/network/proxies", _list)
    t_yes.set_handler("POST", f"{API_BASE}/network/remove-client", _remove)
    t_yes.set_handler("POST", f"{API_BASE}/network/auth-client", _create)
    _stub_exit_endpoints(t_yes, ip=CLEAN_IP)

    out_yes = io.StringIO()
    task = asyncio.create_task(
        run_cli_async(
            ["--yes", "--json"],
            transport=t_yes,
            clock=clock_yes,
            env={"URNETWORK_TOKEN": FAKE_TOKEN},
            stdout=out_yes,
            stderr=io.StringIO(),
        )
    )
    code_yes = await _drive_clock_until_done(task, clock_yes, step=6.0)
    assert code_yes == 0
    p_yes = json.loads(out_yes.getvalue())
    assert p_yes["ok"] is True
    assert p_yes["mode"] == "hunt"
    assert p_yes["status"] == "succeeded"
    assert p_yes["country"]["country_code"] == "US"
    assert p_yes["proxy"]["client_id"] == "cid-new"
    assert p_yes["proxy"]["https_proxy_url"] == "https://toknew1.us.proxy.ur.io:443"
    assert p_yes["report"]["passed"] is True
    assert p_yes["session_revoked"] is False
    removed = t_yes.requests_for("POST", f"{API_BASE}/network/remove-client")
    assert [r.json_body["client_id"] for r in removed] == ["cid-old"]
    assert FAKE_TOKEN not in out_yes.getvalue()


@pytest.mark.asyncio
async def test_hunt_refuses_pro_multi_proxy_non_destructively_even_with_confirm_replace() -> None:
    transport = FakeOutboundTransport()
    _stub_auth_code_login(transport)
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-pro-1"), _make_proxy_entry("cid-pro-2")]},
    )

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = await run_cli_async(
        ["--auth-code", FAKE_AUTH_CODE, "--confirm-replace", "--json"],
        transport=transport,
        clock=FakeClock(),
        env={},
        stdout=stdout,
        stderr=stderr,
    )

    assert exit_code == 1
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["error_code"] == "PRO_MULTI_PROXY_UNSUPPORTED"
    assert payload["session_revoked"] is True
    assert transport.requests_for("POST", f"{API_BASE}/network/remove-client") == []
    assert transport.requests_for("POST", f"{API_BASE}/network/auth-client") == []
    assert len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1


@pytest.mark.asyncio
async def test_hunt_validates_country_and_max_tries() -> None:
    # Invalid --max-tries validated before auth (no outbound calls)
    t1 = FakeOutboundTransport()
    out1 = io.StringIO()
    code1 = await run_cli_async(
        ["--max-tries", "0", "--json"],
        transport=t1,
        clock=FakeClock(),
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=out1,
        stderr=io.StringIO(),
    )
    assert code1 == 2
    assert json.loads(out1.getvalue())["error_code"] == "INVALID_MAX_TRIES"
    assert t1.requests == []

    # Invalid --country
    t2 = FakeOutboundTransport()
    _stub_provider_locations(t2)
    t2.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": []})
    out2 = io.StringIO()
    code2 = await run_cli_async(
        ["--country", "Atlantis", "--json"],
        transport=t2,
        clock=FakeClock(),
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=out2,
        stderr=io.StringIO(),
    )
    assert code2 == 2
    assert json.loads(out2.getvalue())["error_code"] == "INVALID_COUNTRY"


def test_sync_run_cli_entrypoint_check_only_with_country_name() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_provider_locations(transport)
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-sync")]},
    )
    _stub_exit_endpoints(transport, ip=CLEAN_IP)

    stdout = io.StringIO()
    stderr = io.StringIO()
    exit_code = run_cli(
        ["--check-only", "--country", "United States", "--json"],
        transport=transport,
        clock=clock,
        env={"URNETWORK_TOKEN": FAKE_TOKEN},
        stdout=stdout,
        stderr=stderr,
    )
    assert exit_code == 0
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is True
    assert payload["report"]["country_code"] == "US"
    assert payload["session_revoked"] is False


def test_sigint_during_check_only_cancels_promptly_revokes_session_and_exits_130() -> None:
    class _BlockingProbeTransport(FakeOutboundTransport):
        def __init__(self) -> None:
            super().__init__()
            self._sigint_sent = False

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
            if url in ECHO_URLS:
                if not self._sigint_sent:
                    self._sigint_sent = True
                    loop = asyncio.get_running_loop()
                    loop.call_soon(os.kill, os.getpid(), signal.SIGINT)
                # Hang until cancelled by SIGINT.
                await asyncio.Event().wait()
            return await super().request(
                method,
                url,
                headers=headers,
                json_body=json_body,
                proxy_url=proxy_url,
                timeout=timeout,
                follow_redirects=follow_redirects,
            )

    transport = _BlockingProbeTransport()
    _stub_auth_code_login(transport)
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-hang")]},
    )

    stdout = io.StringIO()
    stderr = io.StringIO()

    # Guard against regression hanging forever: fail via SIGALRM after 3 seconds.
    def _alarm_handler(_signum: int, _frame: Any) -> None:
        raise TimeoutError("run_cli --check-only hung instead of cancelling on SIGINT")

    prev_alarm = signal.signal(signal.SIGALRM, _alarm_handler)
    signal.alarm(3)
    try:
        exit_code = run_cli(
            ["--auth-code", FAKE_AUTH_CODE, "--check-only", "--json"],
            transport=transport,
            clock=FakeClock(),
            env={},
            stdout=stdout,
            stderr=stderr,
        )
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, prev_alarm)

    assert exit_code == 130
    payload = json.loads(stdout.getvalue())
    assert payload["ok"] is False
    assert payload["mode"] == "check"
    assert payload["status"] == "cancelled"
    assert payload["session_revoked"] is True
    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_SESSION_ID


@pytest.mark.asyncio
async def test_auth_code_keep_session_skips_upstream_revocation() -> None:
    # 1. --check-only with --keep-session
    t_check = FakeOutboundTransport()
    _stub_auth_code_login(t_check)
    t_check.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": [_make_proxy_entry("cid-keep-check")]},
    )
    _stub_exit_endpoints(t_check, ip=CLEAN_IP)

    out_check = io.StringIO()
    code_check = await run_cli_async(
        ["--auth-code", FAKE_AUTH_CODE, "--check-only", "--keep-session", "--json"],
        transport=t_check,
        clock=FakeClock(),
        env={},
        stdout=out_check,
        stderr=io.StringIO(),
    )
    assert code_check == 0
    payload_check = json.loads(out_check.getvalue())
    assert payload_check["ok"] is True
    assert payload_check["session_revoked"] is False
    assert t_check.requests_for("POST", f"{API_BASE}/network/revoke-session") == []

    # 2. Hunt with --keep-session
    t_hunt = FakeOutboundTransport()
    clock_hunt = FakeClock()
    _stub_auth_code_login(t_hunt)
    _stub_provider_locations(t_hunt)
    proxies_state: list[dict[str, Any]] = []

    def _list(_req: RecordedRequest) -> HttpResponse:
        return HttpResponse(status_code=200, text=json.dumps({"clients": list(proxies_state)}))

    def _create(_req: RecordedRequest) -> HttpResponse:
        entry = _make_proxy_entry("cid-keep-hunt", auth_token="tokKeep1")
        proxies_state[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": "cid-keep-hunt"}))

    t_hunt.set_handler("GET", f"{API_BASE}/network/proxies", _list)
    t_hunt.set_handler("POST", f"{API_BASE}/network/auth-client", _create)
    _stub_exit_endpoints(t_hunt, ip=CLEAN_IP)

    out_hunt = io.StringIO()
    task = asyncio.create_task(
        run_cli_async(
            ["--auth-code", FAKE_AUTH_CODE, "--keep-session", "--json"],
            transport=t_hunt,
            clock=clock_hunt,
            env={},
            stdout=out_hunt,
            stderr=io.StringIO(),
        )
    )
    code_hunt = await _drive_clock_until_done(task, clock_hunt, step=6.0)
    assert code_hunt == 0
    payload_hunt = json.loads(out_hunt.getvalue())
    assert payload_hunt["ok"] is True
    assert payload_hunt["status"] == "succeeded"
    assert payload_hunt["session_revoked"] is False
    assert t_hunt.requests_for("POST", f"{API_BASE}/network/revoke-session") == []





