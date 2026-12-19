"""High-seam integration tests for Ticket #4: Locations, Safety Guards & Live SSE Hunts."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport, RecordedRequest
from urnetwork_reroll.config import Settings
from urnetwork_reroll.core.boundaries import HttpResponse, TransportError
from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL
from urnetwork_reroll.web.app import create_app

API_BASE = "https://api.bringyour.com"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.ticket4-secret-jwt.sig"
FAKE_AUTH_CODE = "UR-HUNT-AUTH-CODE-444"
FAKE_UPSTREAM_SESSION_ID = "11111111-2222-4333-8444-555555555555"
US_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e747c"
JP_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e0081"


def _make_proxy_entry(
    client_id: str,
    *,
    description: str = "HTTPS proxy · United States",
    auth_token: str = "tokHunt1",
    proxy_host: str = "us.proxy.ur.io",
    https_port: int = 443,
    http_port: int = 7172,
) -> dict:
    return {
        "client_id": client_id,
        "description": description,
        "device_spec": "resident proxy",
        "create_time": "2026-12-18T12:00:00Z",
        "proxy_client": {
            "client_id": client_id,
            "proxy_id": f"proxy-{client_id}",
            "https_proxy_url": f"https://{auth_token.lower()}.{proxy_host}:{https_port}",
            "auth_token": auth_token,
            "proxy_host": proxy_host,
            "http_proxy_port": http_port,
            "https_proxy_port": https_port,
            "create_time": "2026-12-18T12:00:00Z",
        },
    }


def _stub_session(transport: FakeOutboundTransport, clients: list[dict]) -> None:
    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": clients})
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})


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
                    "location_id": JP_LOCATION_ID,
                    "location_type": "country",
                    "name": "Japan",
                    "country_code": "jp",
                    "provider_count": 12,
                    "stable": True,
                },
                {
                    "location_id": "city-tokyo",
                    "location_type": "city",
                    "name": "Tokyo",
                    "country_code": "jp",
                    "provider_count": 8,
                    "stable": True,
                },
            ]
        },
    )


@pytest.mark.asyncio
async def test_get_locations_returns_cached_countries_and_server_limits() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_provider_locations(transport)

    app = create_app(
        transport=transport,
        clock=clock,
        settings=Settings(max_rolls_default=15, max_rolls_hard_limit=25),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp1 = await client.get("/api/locations")
        resp2 = await client.get("/api/locations")

    assert resp1.status_code == 200
    body = resp1.json()
    assert body["default_country_code"] == "US"
    assert body["limits"]["max_rolls_default"] == 15
    assert body["limits"]["max_rolls_hard_limit"] == 25
    assert [c["country_code"] for c in body["countries"]] == ["JP", "US"]
    assert body["countries"][1]["location_id"] == US_LOCATION_ID
    assert body["countries"][1]["provider_count"] == 55
    assert resp2.status_code == 200
    assert len(transport.requests_for("GET", f"{API_BASE}/network/provider-locations")) == 1


@pytest.mark.asyncio
async def test_start_hunt_pre_stream_safety_and_validation_guards() -> None:
    # 1. Unauthenticated -> 401 SESSION_EXPIRED JSON (not SSE)
    t_unauth = FakeOutboundTransport()
    _stub_provider_locations(t_unauth)
    app_unauth = create_app(transport=t_unauth, clock=FakeClock(), settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_unauth),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/hunts", json={"country_code": "US", "max_rolls": 3})
        cancel_unauth = await client.post("/api/hunts/cancel")
    assert resp.status_code == 401
    assert resp.headers["content-type"].startswith("application/json")
    assert resp.json()["error_code"] == "SESSION_EXPIRED"
    assert cancel_unauth.status_code == 401
    assert cancel_unauth.json()["error_code"] == "SESSION_EXPIRED"

    # 2. >1 Proxy (Pro plan) -> 409 PRO_MULTI_PROXY_UNSUPPORTED, non-destructive
    t_pro = FakeOutboundTransport()
    _stub_provider_locations(t_pro)
    _stub_session(
        t_pro,
        clients=[_make_proxy_entry("cid-1"), _make_proxy_entry("cid-2", auth_token="tokHunt2")],
    )
    app_pro = create_app(transport=t_pro, clock=FakeClock(), settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_pro),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        pro_resp = await client.post(
            "/api/hunts",
            json={"country_code": "US", "max_rolls": 3, "confirm_replace": True},
        )
    assert pro_resp.status_code == 409
    assert pro_resp.headers["content-type"].startswith("application/json")
    assert pro_resp.json()["error_code"] == "PRO_MULTI_PROXY_UNSUPPORTED"
    assert t_pro.requests_for("POST", f"{API_BASE}/network/remove-client") == []
    assert t_pro.requests_for("POST", f"{API_BASE}/network/auth-client") == []

    # 3. 1 Proxy without confirm_replace -> 409 CONFIRM_REPLACE_REQUIRED, non-destructive
    t_one = FakeOutboundTransport()
    _stub_provider_locations(t_one)
    _stub_session(t_one, clients=[_make_proxy_entry("cid-existing")])
    app_one = create_app(
        transport=t_one,
        clock=FakeClock(),
        settings=Settings(max_rolls_hard_limit=10),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_one),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        confirm_resp = await client.post(
            "/api/hunts",
            json={"country_code": "US", "max_rolls": 3, "confirm_replace": False},
        )
        bad_country = await client.post(
            "/api/hunts",
            json={"country_code": "ZZ", "max_rolls": 3, "confirm_replace": True},
        )
        too_many_rolls = await client.post(
            "/api/hunts",
            json={"country_code": "US", "max_rolls": 11, "confirm_replace": True},
        )
        zero_rolls = await client.post(
            "/api/hunts",
            json={"country_code": "US", "max_rolls": 0, "confirm_replace": True},
        )
        cancel_idle = await client.post("/api/hunts/cancel")

    assert confirm_resp.status_code == 409
    assert confirm_resp.json()["error_code"] == "CONFIRM_REPLACE_REQUIRED"
    assert bad_country.status_code == 422
    assert bad_country.json()["error_code"] == "INVALID_COUNTRY"
    assert too_many_rolls.status_code == 422
    assert too_many_rolls.json()["error_code"] == "MAX_ROLLS_EXCEEDED"
    assert zero_rolls.status_code == 422
    assert zero_rolls.json()["error_code"] == "INVALID_MAX_ROLLS"
    assert cancel_idle.status_code == 200
    assert cancel_idle.json() == {"cancelled": False}
    assert t_one.requests_for("POST", f"{API_BASE}/network/remove-client") == []
    assert t_one.requests_for("POST", f"{API_BASE}/network/auth-client") == []


def _parse_sse_stream(raw: str) -> tuple[list[tuple[str, dict[str, Any]]], int]:
    events: list[tuple[str, dict[str, Any]]] = []
    keepalives = 0
    for block in raw.split("\n\n"):
        if not block.strip():
            continue
        lines = block.splitlines()
        if all(line.startswith(":") for line in lines):
            keepalives += sum(1 for line in lines if "keepalive" in line)
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in lines:
            if line.startswith(":"):
                if "keepalive" in line:
                    keepalives += 1
            elif line.startswith("event:"):
                event_name = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:") :].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events, keepalives


async def _wait_for_sleepers(clock: FakeClock, expected_min: int = 1) -> None:
    for _ in range(50):
        if len(clock._waiters) >= expected_min:  # noqa: SLF001
            return
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_hunt_sse_multi_roll_progression_short_circuits_and_succeeds(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=1_000.0)
    _stub_provider_locations(transport)

    # Dynamic proxy state simulating URnetwork delete -> create lifecycle.
    current_clients: list[dict] = [_make_proxy_entry("cid-old", auth_token="tokOld")]
    created_seq = 0
    created_proxies = [
        _make_proxy_entry("cid-roll-1", auth_token="tokRoll1"),
        _make_proxy_entry("cid-roll-2", auth_token="tokRoll2"),
    ]

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(current_clients)}),
        ),
    )

    def _handle_remove(req: RecordedRequest) -> HttpResponse:
        target_cid = (req.json_body or {}).get("client_id")
        current_clients[:] = [c for c in current_clients if c["client_id"] != target_cid]
        return HttpResponse(status_code=200, text="{}")

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        nonlocal created_seq
        entry = created_proxies[created_seq]
        created_seq += 1
        current_clients[:] = [entry]
        return HttpResponse(
            status_code=200,
            text=json.dumps({"client_id": entry["client_id"]}),
        )

    transport.set_handler("POST", f"{API_BASE}/network/remove-client", _handle_remove)
    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    # Roll 1 proxy (tokRoll1) -> datacenter IP (45.83.220.55) fails IPPure -> must short-circuit!
    # Roll 2 proxy (tokRoll2) -> clean US residential IP (73.88.14.21) passes everything!
    dc_ip = "45.83.220.55"
    res_ip = "73.88.14.21"
    roll1_proxy = "https://tokroll1.us.proxy.ur.io:443"
    roll2_proxy = "https://tokroll2.us.proxy.ur.io:443"

    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda req: HttpResponse(
                status_code=200,
                text=f"{dc_ip if req.proxy_url == roll1_proxy else res_ip}\n",
            ),
        )

    def _handle_ippure(req: RecordedRequest) -> HttpResponse:
        if req.proxy_url == roll1_proxy:
            return HttpResponse(
                status_code=200,
                text=json.dumps(
                    {
                        "ip": dc_ip,
                        "isResidential": False,
                        "isBroadcast": False,
                        "fraudScore": 91,
                        "countryCode": "US",
                        "asOrganization": "Hosting Corp",
                    }
                ),
            )
        return HttpResponse(
            status_code=200,
            text=json.dumps(
                {
                    "ip": res_ip,
                    "isResidential": True,
                    "isBroadcast": False,
                    "fraudScore": 12,
                    "countryCode": "US",
                    "asn": 20115,
                    "asOrganization": "Charter Communications",
                    "city": "Austin",
                    "region": "Texas",
                }
            ),
        )

    transport.set_handler("GET", IPPURE_URL, _handle_ippure)
    transport.set_json_handler(
        "GET",
        f"https://proxycheck.io/v2/{res_ip}?vpn=1&asn=1&risk=1",
        {
            "status": "ok",
            res_ip: {
                "provider": "Charter Communications",
                "asn": "AS20115",
                "city": "Austin",
                "region": "Texas",
                "isocode": "US",
                "proxy": "no",
                "type": "Residential",
                "risk": 5,
                "devices": {"address": 1, "subnet": 4},
            },
        },
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{res_ip}",
        lambda _req: HttpResponse(
            status_code=200,
            text='<pre>{"score": "8", "risk": "low", "is_blacklisted_external": false}</pre>',
        ),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{res_ip}",
        {"port43": "whois.arin.net", "name": "CHARTER-NET", "country": "US"},
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())

    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

            hunt_task = asyncio.create_task(
                client.post(
                    "/api/hunts",
                    json={
                        "country_code": "US",
                        "max_rolls": 5,
                        "confirm_replace": True,
                        "revoke_on_success": False,
                    },
                )
            )
            # Advance through Roll 1 warmup (6s) and Roll 2 warmup (6s).
            for _ in range(4):
                await asyncio.sleep(0)
                if hunt_task.done():
                    break
                await clock.advance(6.0)

            resp = await hunt_task

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["x-accel-buffering"] == "no"

    events, _ = _parse_sse_stream(resp.text)
    lifecycle_events = [(name, data) for name, data in events if name != "roll_progress"]
    event_names = [name for name, _ in lifecycle_events]
    assert event_names == [
        "hunt_started",
        "roll_started",
        "roll_result",
        "roll_started",
        "roll_result",
        "hunt_succeeded",
    ]

    # Verify live roll_progress milestones streamed over SSE for Roll 1 (short-circuited) & Roll 2.
    roll1_prog = [
        data for name, data in events if name == "roll_progress" and data["roll_number"] == 1
    ]
    assert [
        (d["phase"], d.get("stage"), d.get("stage_status")) for d in roll1_prog
    ] == [
        ("creating_proxy", None, None),
        ("warming_up", None, None),
        ("screening_stage", "single_exit", "running"),
        ("screening_stage", "single_exit", "pass"),
        ("screening_stage", "ippure", "running"),
        ("screening_stage", "ippure", "fail"),
    ]
    assert roll1_prog[3]["ip"] == dc_ip

    roll2_prog = [
        data for name, data in events if name == "roll_progress" and data["roll_number"] == 2
    ]
    assert [
        (d["phase"], d.get("stage"), d.get("stage_status")) for d in roll2_prog[:6]
    ] == [
        ("creating_proxy", None, None),
        ("warming_up", None, None),
        ("screening_stage", "single_exit", "running"),
        ("screening_stage", "single_exit", "pass"),
        ("screening_stage", "ippure", "running"),
        ("screening_stage", "ippure", "pass"),
    ]
    assert roll2_prog[3]["ip"] == res_ip
    assert set((d.get("stage"), d.get("stage_status")) for d in roll2_prog[6:]) == {
        ("proxycheck", "running"),
        ("scamalytics", "running"),
        ("rdap", "running"),
        ("proxycheck", "pass"),
        ("scamalytics", "info"),
        ("rdap", "info"),
    }

    # Verify delete-then-create with exact SINGLE_EXIT_PROFILE.
    removes = transport.requests_for("POST", f"{API_BASE}/network/remove-client")
    assert [r.json_body["client_id"] for r in removes] == ["cid-old", "cid-roll-1"]

    creates = transport.requests_for("POST", f"{API_BASE}/network/auth-client")
    assert len(creates) == 2
    for create_req in creates:
        init_state = create_req.json_body["proxy_config"]["initial_device_state"]
        assert init_state["location"]["connect_location_id"]["location_id"] == US_LOCATION_ID
        assert init_state["performance_profile"] == {
            "window_type": "quality",
            "window_size": {
                "window_size_min": 1,
                "window_size_max": 1,
                "window_size_hard_max": 1,
            },
        }

    # Verify short-circuit: Roll 1 datacenter IP never queried proxycheck/scamalytics/RDAP!
    dc_pc_url = f"https://proxycheck.io/v2/{dc_ip}?vpn=1&asn=1&risk=1"
    assert transport.requests_for("GET", dc_pc_url) == []
    assert transport.requests_for("GET", f"https://scamalytics.com/ip/{dc_ip}") == []
    assert transport.requests_for("GET", f"https://rdap.arin.net/registry/ip/{dc_ip}") == []

    # Verify Roll 1 & Roll 2 payloads and hunt_succeeded payload.
    roll1_data = lifecycle_events[2][1]
    assert roll1_data["roll_number"] == 1
    assert roll1_data["passed"] is False
    assert "proxycheck" not in roll1_data["report"]["stages"]

    succeeded_data = lifecycle_events[5][1]
    assert succeeded_data["roll_number"] == 2
    assert succeeded_data["proxy"]["https_proxy_url"] == roll2_proxy
    assert succeeded_data["report"]["ip"] == res_ip
    assert succeeded_data["report"]["passed"] is True
    assert succeeded_data["session_revoked"] is False

    # Never leak by_jwt.
    assert FAKE_JWT not in resp.text
    for rec in caplog.records:
        assert FAKE_JWT not in rec.getMessage()


@pytest.mark.asyncio
async def test_hunt_sse_handles_transient_failures_single_exit_drift_and_exhaustion() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=2_000.0)
    _stub_provider_locations(transport)

    # Start with 0 Proxies -> no confirm_replace needed, no initial remove-client call!
    current_clients: list[dict] = []
    roll_idx = 0
    roll_entries = [
        _make_proxy_entry("cid-r1", auth_token="tokR1"),
        _make_proxy_entry("cid-r2", auth_token="tokR2"),
        _make_proxy_entry("cid-r3", auth_token="tokR3"),
    ]

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(current_clients)}),
        ),
    )

    def _handle_remove(req: RecordedRequest) -> HttpResponse:
        cid = (req.json_body or {}).get("client_id")
        current_clients[:] = [c for c in current_clients if c["client_id"] != cid]
        return HttpResponse(status_code=200, text="{}")

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        nonlocal roll_idx
        if roll_idx == 0:
            # Roll 1: transient upstream error while creating Proxy -> record failed Roll & continue
            roll_idx += 1
            return HttpResponse(status_code=503, text='{"error": {"message": "temporary outage"}}')
        entry = roll_entries[roll_idx]
        roll_idx += 1
        current_clients[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("POST", f"{API_BASE}/network/remove-client", _handle_remove)
    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    # Roll 2 proxy (tokR2): all echo probes timeout -> Single-Exit fails, IPPure skipped
    # Roll 3 proxy (tokR3): multi-exit drift -> Single-Exit fails, IPPure skipped
    r2_proxy = "https://tokr2.us.proxy.ur.io:443"
    for idx, url in enumerate(ECHO_URLS):
        def _make_echo_handler(probe_idx: int):
            def _handler(req: RecordedRequest) -> HttpResponse | Exception:
                if req.proxy_url == r2_proxy:
                    return TransportError("proxy connect timed out")
                ip = "73.88.14.21" if probe_idx % 2 == 0 else "185.199.108.5"
                return HttpResponse(status_code=200, text=f"{ip}\n")
            return _handler
        transport.set_handler("GET", url, _make_echo_handler(idx))

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        hunt_task = asyncio.create_task(
            client.post(
                "/api/hunts",
                json={"country_code": "US", "max_rolls": 3, "confirm_replace": False},
            )
        )
        for _ in range(6):
            await asyncio.sleep(0)
            if hunt_task.done():
                break
            await clock.advance(6.0)
        resp = await hunt_task

    assert resp.status_code == 200
    events, _ = _parse_sse_stream(resp.text)
    lifecycle_events = [(name, data) for name, data in events if name != "roll_progress"]
    assert [name for name, _ in lifecycle_events] == [
        "hunt_started",
        "roll_started",
        "roll_result",
        "roll_started",
        "roll_result",
        "roll_started",
        "roll_result",
        "hunt_exhausted",
    ]
    # Roll 1 failed transiently with error string
    assert lifecycle_events[2][1]["passed"] is False
    assert "temporary outage" in lifecycle_events[2][1]["error"]
    # Roll 2 & Roll 3 failed Single-Exit Lock -> IPPure never called!
    roll2_single_exit = lifecycle_events[4][1]["report"]["stages"]["single_exit"]
    assert roll2_single_exit["reason"] == "insufficient_probes"
    assert lifecycle_events[6][1]["report"]["stages"]["single_exit"]["reason"] == "multi_exit"
    assert transport.requests_for("GET", IPPURE_URL) == []
    # Exhausted payload
    assert lifecycle_events[7][1] == {"rolls_attempted": 3, "max_rolls": 3}
    # Only Roll 2's proxy was deleted before Roll 3 (Roll 1 never created one).
    removes = transport.requests_for("POST", f"{API_BASE}/network/remove-client")
    assert [r.json_body["client_id"] for r in removes] == ["cid-r2"]


@pytest.mark.asyncio
async def test_hunt_sse_rate_limit_65s_cooldown_emits_15s_keepalives_and_resumes() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=3_000.0)
    _stub_provider_locations(transport)

    current_clients: list[dict] = []
    create_calls = 0
    res_ip = "73.88.14.21"
    entry = _make_proxy_entry("cid-after-rl", auth_token="tokAfterRl")

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(current_clients)}),
        ),
    )

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        nonlocal create_calls
        create_calls += 1
        if create_calls == 1:
            return HttpResponse(
                status_code=200,
                text=json.dumps({"error": {"message": "Rate limit: max 5 clients a minute"}}),
            )
        current_clients[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda _req: HttpResponse(status_code=200, text=f"{res_ip}\n"),
        )
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": res_ip,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": 5,
            "countryCode": "US",
            "asOrganization": "Comcast Cable",
        },
    )
    transport.set_json_handler(
        "GET",
        f"https://proxycheck.io/v2/{res_ip}?vpn=1&asn=1&risk=1",
        {
            "status": "ok",
            res_ip: {
                "provider": "Comcast Cable",
                "asn": "AS7922",
                "city": "Denver",
                "region": "Colorado",
                "isocode": "US",
                "proxy": "no",
                "type": "Residential",
                "risk": 0,
            },
        },
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{res_ip}",
        lambda _req: HttpResponse(status_code=200, text='<pre>{"score": "0", "risk": "low"}</pre>'),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{res_ip}",
        {"port43": "whois.arin.net"},
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        hunt_task = asyncio.create_task(
            client.post("/api/hunts", json={"country_code": "US", "max_rolls": 3})
        )
        await _wait_for_sleepers(clock, expected_min=2)
        # Advance 15s x 4 = 60s -> should trigger 4 keepalives, still in 65s cooldown!
        for _ in range(4):
            await clock.advance(15.0)
        assert not hunt_task.done()
        # Advance remaining 5s -> cooldown completes, retry succeeds, enters 6s warmup
        await clock.advance(5.0)
        assert not hunt_task.done()
        # Advance 6s warmup -> screening passes and Hunt succeeds!
        await clock.advance(6.0)
        resp = await hunt_task

    assert resp.status_code == 200
    events, keepalives = _parse_sse_stream(resp.text)
    lifecycle_events = [(name, data) for name, data in events if name != "roll_progress"]
    assert [name for name, _ in lifecycle_events] == [
        "hunt_started",
        "roll_started",
        "rate_limited",
        "roll_result",
        "hunt_succeeded",
    ]
    assert lifecycle_events[2][1]["roll_number"] == 1
    assert lifecycle_events[2][1]["cooldown_seconds"] == 65
    assert keepalives >= 4
    assert 65 in clock.sleep_calls
    assert 15.0 in clock.sleep_calls
    assert create_calls == 2


@pytest.mark.asyncio
async def test_cancel_hunt_mid_rate_limit_cooldown_terminates_promptly() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=4_000.0)
    _stub_provider_locations(transport)

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": []})
    transport.set_handler(
        "POST",
        f"{API_BASE}/network/auth-client",
        lambda _req: HttpResponse(
            status_code=429,
            text='{"error": {"message": "too many requests"}}',
        ),
    )
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        hunt_task = asyncio.create_task(
            client.post("/api/hunts", json={"country_code": "US", "max_rolls": 5})
        )
        await _wait_for_sleepers(clock, expected_min=2)
        assert not hunt_task.done()

        # Cancel mid-cooldown without advancing clock 65s!
        cancel_resp = await client.post("/api/hunts/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json() == {"cancelled": True}

        resp = await asyncio.wait_for(hunt_task, timeout=2.0)

    assert clock.now() == 4_000.0
    events, _ = _parse_sse_stream(resp.text)
    lifecycle_events = [(name, data) for name, data in events if name != "roll_progress"]
    assert [name for name, _ in lifecycle_events] == [
        "hunt_started",
        "roll_started",
        "rate_limited",
        "hunt_cancelled",
    ]
    assert lifecycle_events[3][1] == {"rolls_attempted": 0}


@pytest.mark.asyncio
async def test_revoke_on_success_emits_hunt_succeeded_before_upstream_revoke() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=5_000.0)
    _stub_provider_locations(transport)

    res_ip = "73.88.14.21"
    entry = _make_proxy_entry("cid-win", auth_token="tokWin")
    current_clients: list[dict] = []

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(current_clients)}),
        ),
    )

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        current_clients[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda _req: HttpResponse(status_code=200, text=f"{res_ip}\n"),
        )
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": res_ip,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": 4,
            "countryCode": "US",
            "asOrganization": "Cox Communications",
        },
    )
    transport.set_json_handler(
        "GET",
        f"https://proxycheck.io/v2/{res_ip}?vpn=1&asn=1&risk=1",
        {
            "status": "ok",
            res_ip: {
                "provider": "Cox Communications Inc.",
                "asn": "AS22773",
                "city": "Phoenix",
                "region": "Arizona",
                "isocode": "US",
                "proxy": "no",
                "type": "Business",
                "risk": 2,
            },
        },
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{res_ip}",
        lambda _req: HttpResponse(status_code=200, text='<pre>{"score": "2", "risk": "low"}</pre>'),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{res_ip}",
        {"port43": "whois.arin.net"},
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())

    # Observe ASGI wire ordering: revoke-session must NOT fire before hunt_succeeded is sent!
    revoke_count_at_success_emit: list[int] = []

    async def observed_app(scope, receive, send):
        async def observed_send(message):
            if message.get("type") == "http.response.body":
                body_bytes = message.get("body", b"")
                if b"event: hunt_succeeded" in body_bytes:
                    revoke_count_at_success_emit.append(
                        len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session"))
                    )
            await send(message)

        await app(scope, receive, observed_send)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=observed_app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        hunt_task = asyncio.create_task(
            client.post(
                "/api/hunts",
                json={
                    "country_code": "US",
                    "max_rolls": 3,
                    "revoke_on_success": True,
                },
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)
        await clock.advance(6.0)
        resp = await hunt_task

        # Session must now be gone from RAM and upstream revoked.
        current = await client.get("/api/sessions/current")

    assert resp.status_code == 200
    events, _ = _parse_sse_stream(resp.text)
    succeeded = [data for name, data in events if name == "hunt_succeeded"]
    assert len(succeeded) == 1
    assert succeeded[0]["session_revoked"] is True
    assert succeeded[0]["proxy"]["https_proxy_url"] == "https://tokwin.us.proxy.ur.io:443"
    assert succeeded[0]["report"]["ip"] == res_ip

    # Ordering guarantee: 0 revoke calls on hunt_succeeded wire emit, 1 after stream ends.
    assert revoke_count_at_success_emit == [0]
    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID

    assert current.status_code == 200
    assert current.json()["connected"] is False


@pytest.mark.asyncio
async def test_client_sse_disconnect_cancels_active_hunt_and_cleans_up() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=6_000.0)
    _stub_provider_locations(transport)

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": []})
    transport.set_handler(
        "POST",
        f"{API_BASE}/network/auth-client",
        lambda _req: HttpResponse(
            status_code=429,
            text='{"error": {"message": "max 5 clients a minute"}}',
        ),
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect_resp = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect_resp.status_code == 200
        cookie_val = client.cookies.get("urnetwork_session")
        assert cookie_val

    # Drive raw ASGI request to simulate mid-stream client disconnect cleanly.
    disconnect_event = asyncio.Event()
    body_sent = False
    received_chunks: list[bytes] = []

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {
                "type": "http.request",
                "body": json.dumps({"country_code": "US", "max_rolls": 5}).encode(),
                "more_body": False,
            }
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message.get("type") == "http.response.body":
            received_chunks.append(message.get("body", b""))

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/hunts",
        "raw_path": b"/api/hunts",
        "query_string": b"",
        "headers": [
            (b"content-type", b"application/json"),
            (b"cookie", f"urnetwork_session={cookie_val}".encode()),
        ],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }

    asgi_task = asyncio.create_task(app(scope, receive, send))
    await _wait_for_sleepers(clock, expected_min=2)
    assert not asgi_task.done()

    # Simulate client closing connection mid-cooldown.
    disconnect_event.set()
    await asyncio.wait_for(asgi_task, timeout=2.0)

    # All waiters (cooldown + keepalive) must be cleaned up and active hunt unregistered.
    assert clock._waiters == []  # noqa: SLF001
    assert app.state.sessions.cancel_hunt(cookie_val) is False


@pytest.mark.asyncio
async def test_revoke_on_success_still_revokes_when_client_closes_sse_immediately() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=7_000.0)
    _stub_provider_locations(transport)

    res_ip = "73.88.14.21"
    entry = _make_proxy_entry("cid-win-abort", auth_token="tokWinAbort")
    current_clients: list[dict] = []

    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(current_clients)}),
        ),
    )

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        current_clients[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda _req: HttpResponse(status_code=200, text=f"{res_ip}\n"),
        )
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": res_ip,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": 4,
            "countryCode": "US",
            "asOrganization": "Cox Communications",
        },
    )
    transport.set_json_handler(
        "GET",
        f"https://proxycheck.io/v2/{res_ip}?vpn=1&asn=1&risk=1",
        {
            "status": "ok",
            res_ip: {
                "provider": "Cox Communications Inc.",
                "asn": "AS22773",
                "city": "Phoenix",
                "region": "Arizona",
                "isocode": "US",
                "proxy": "no",
                "type": "Residential",
                "risk": 2,
            },
        },
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{res_ip}",
        lambda _req: HttpResponse(status_code=200, text='<pre>{"score": "2", "risk": "low"}</pre>'),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{res_ip}",
        {"port43": "whois.arin.net"},
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect_resp = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect_resp.status_code == 200
        cookie_val = client.cookies.get("urnetwork_session")
        assert cookie_val

    disconnect_event = asyncio.Event()
    body_sent = False
    received_chunks: list[bytes] = []
    revoke_count_at_success_emit: list[int] = []

    async def receive():
        nonlocal body_sent
        if not body_sent:
            body_sent = True
            return {
                "type": "http.request",
                "body": json.dumps(
                    {
                        "country_code": "US",
                        "max_rolls": 3,
                        "revoke_on_success": True,
                    }
                ).encode(),
                "more_body": False,
            }
        await disconnect_event.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message.get("type") == "http.response.body":
            chunk = message.get("body", b"")
            received_chunks.append(chunk)
            if b"event: hunt_succeeded" in chunk:
                revoke_count_at_success_emit.append(
                    len(transport.requests_for("POST", f"{API_BASE}/network/revoke-session"))
                )
                # Client immediately disconnects/aborts SSE stream upon receiving hunt_succeeded!
                disconnect_event.set()
                await asyncio.sleep(0)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/hunts",
        "raw_path": b"/api/hunts",
        "query_string": b"",
        "headers": [
            (b"content-type", b"application/json"),
            (b"cookie", f"urnetwork_session={cookie_val}".encode()),
        ],
        "client": ("127.0.0.1", 12346),
        "server": ("testserver", 80),
    }

    asgi_task = asyncio.create_task(app(scope, receive, send))
    await _wait_for_sleepers(clock, expected_min=2)
    await clock.advance(6.0)
    await asyncio.wait_for(asgi_task, timeout=2.0)

    raw_stream = b"".join(received_chunks).decode("utf-8")
    events, _ = _parse_sse_stream(raw_stream)
    assert any(name == "hunt_succeeded" for name, _ in events)
    assert revoke_count_at_success_emit == [0]

    # Even though the client closed immediately upon receiving hunt_succeeded,
    # the Session MUST be revoked upstream and evicted from RAM!
    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID
    assert app.state.sessions.active_count() == 0
    assert app.state.concurrency_guard.active_global == 0

