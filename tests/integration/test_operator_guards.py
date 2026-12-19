"""High-seam integration tests for Ticket #5: Operator Guards, CF IP Trust & Env Config."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport, RecordedRequest
from urnetwork_reroll.core.boundaries import HttpResponse
from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL
from urnetwork_reroll.core.transport_httpx import sanitize_url_for_error
from urnetwork_reroll.web.app import create_app
from urnetwork_reroll.web.config import Settings

API_BASE = "https://api.bringyour.com"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.ticket5-secret-jwt.sig"
FAKE_AUTH_CODE = "UR-GUARDS-AUTH-CODE-555"
FAKE_UPSTREAM_SESSION_ID = "55555555-2222-4333-8444-666666666666"
FAKE_PROXYCHECK_KEY = "pc-super-secret-operator-key-987654"
US_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e747c"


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
                    "provider_count": 42,
                    "stable": True,
                }
            ]
        },
    )


def _stub_session(transport: FakeOutboundTransport, clients: list[dict] | None = None) -> None:
    transport.set_json_handler("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": clients or []},
    )
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})


def test_settings_from_env_defaults_overrides_validation_and_secret_redaction() -> None:
    defaults = Settings.from_env({})
    assert defaults.max_concurrent_hunts_per_ip == 1
    assert defaults.max_concurrent_hunts_global == 10
    assert defaults.max_rolls_default == 15
    assert defaults.max_rolls_hard_limit == 30
    assert defaults.session_idle_timeout_seconds == 900
    assert defaults.trust_cf_connecting_ip is False
    assert defaults.proxycheck_api_key is None

    custom = Settings.from_env(
        {
            "MAX_CONCURRENT_HUNTS_PER_IP": "2",
            "MAX_CONCURRENT_HUNTS_GLOBAL": "25",
            "MAX_ROLLS_HARD_LIMIT": "8",
            "SESSION_IDLE_TIMEOUT_SECONDS": "120",
            "TRUST_CF_CONNECTING_IP": "true",
            "PROXYCHECK_API_KEY": f"  {FAKE_PROXYCHECK_KEY}  ",
        }
    )
    assert custom.max_concurrent_hunts_per_ip == 2
    assert custom.max_concurrent_hunts_global == 25
    assert custom.max_rolls_hard_limit == 8
    # Default max_rolls (15) must clamp automatically to MAX_ROLLS_HARD_LIMIT (8).
    assert custom.max_rolls_default == 8
    assert custom.session_idle_timeout_seconds == 120
    assert custom.trust_cf_connecting_ip is True
    assert custom.proxycheck_api_key == FAKE_PROXYCHECK_KEY
    # Secret must never appear in repr().
    assert FAKE_PROXYCHECK_KEY not in repr(custom)

    with pytest.raises(ValueError, match="MAX_CONCURRENT_HUNTS_PER_IP"):
        Settings.from_env({"MAX_CONCURRENT_HUNTS_PER_IP": "0"})
    with pytest.raises(ValueError, match="MAX_CONCURRENT_HUNTS_GLOBAL"):
        Settings.from_env({"MAX_CONCURRENT_HUNTS_GLOBAL": "-1"})
    with pytest.raises(ValueError, match="MAX_ROLLS_HARD_LIMIT"):
        Settings.from_env({"MAX_ROLLS_HARD_LIMIT": "abc"})
    with pytest.raises(ValueError, match="SESSION_IDLE_TIMEOUT_SECONDS"):
        Settings.from_env({"SESSION_IDLE_TIMEOUT_SECONDS": "0"})
    with pytest.raises(ValueError, match="TRUST_CF_CONNECTING_IP"):
        Settings.from_env({"TRUST_CF_CONNECTING_IP": "maybe"})


@pytest.mark.asyncio
async def test_runtime_limits_exposed_on_health_config_locations_without_leaking_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=1_000.0)
    _stub_provider_locations(transport)
    _stub_session(transport)

    settings = Settings.from_env(
        {
            "MAX_CONCURRENT_HUNTS_PER_IP": "2",
            "MAX_CONCURRENT_HUNTS_GLOBAL": "12",
            "MAX_ROLLS_HARD_LIMIT": "10",
            "SESSION_IDLE_TIMEOUT_SECONDS": "180",
            "TRUST_CF_CONNECTING_IP": "true",
            "PROXYCHECK_API_KEY": FAKE_PROXYCHECK_KEY,
        }
    )
    app = create_app(transport=transport, clock=clock, settings=settings)

    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            health_resp = await client.get("/api/health")
            config_resp = await client.get("/api/config")
            locations_resp = await client.get("/api/locations")
            session_resp = await client.get("/api/sessions/current")

    assert health_resp.status_code == 200
    health_body = health_resp.json()
    assert health_body["status"] == "ok"
    assert health_body["limits"] == {
        "max_rolls_default": 10,
        "max_rolls_hard_limit": 10,
        "session_idle_timeout_seconds": 180,
        "max_concurrent_hunts_per_ip": 2,
        "max_concurrent_hunts_global": 12,
    }

    assert config_resp.status_code == 200
    assert config_resp.json() == health_body["limits"]
    assert locations_resp.status_code == 200
    assert locations_resp.json()["limits"] == health_body["limits"]
    assert session_resp.status_code == 200
    assert session_resp.json()["limits"] == health_body["limits"]

    for resp in (health_resp, config_resp, locations_resp, session_resp):
        assert FAKE_PROXYCHECK_KEY not in resp.text
        assert "proxycheck_api_key" not in resp.text
    for rec in caplog.records:
        assert FAKE_PROXYCHECK_KEY not in rec.getMessage()


@pytest.mark.asyncio
async def test_session_idle_timeout_seconds_from_env_expires_and_revokes_session() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=5_000.0)
    _stub_session(transport)

    settings = Settings.from_env({"SESSION_IDLE_TIMEOUT_SECONDS": "120"})
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200

        # Still active at 119s
        await clock.advance(119.0)
        still_active = await client.get("/api/sessions/current")
        assert still_active.status_code == 200
        assert still_active.json()["connected"] is True

        # Idle for 120s -> automatically expired and revoked upstream
        await clock.advance(120.0)
        expired = await client.get("/api/sessions/current")
        assert expired.status_code == 200
        assert expired.json()["connected"] is False

    revokes = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revokes) == 1
    assert revokes[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID


def _make_proxy_entry(client_id: str, auth_token: str = "tokGuard1") -> dict:
    return {
        "client_id": client_id,
        "description": "HTTPS proxy · United States",
        "device_spec": "resident proxy",
        "create_time": "2026-12-18T12:00:00Z",
        "proxy_client": {
            "client_id": client_id,
            "proxy_id": f"proxy-{client_id}",
            "https_proxy_url": f"https://{auth_token.lower()}.us.proxy.ur.io:443",
            "auth_token": auth_token,
            "proxy_host": "us.proxy.ur.io",
            "http_proxy_port": 7172,
            "https_proxy_port": 443,
            "create_time": "2026-12-18T12:00:00Z",
        },
    }


def _stub_clean_residential_exit(
    transport: FakeOutboundTransport,
    *,
    ip: str = "73.88.14.21",
    proxycheck_api_key: str | None = None,
) -> str:
    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda _req, target_ip=ip: HttpResponse(status_code=200, text=f"{target_ip}\n"),
        )
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": ip,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": 7,
            "countryCode": "US",
            "asn": 20115,
            "asOrganization": "Charter Communications",
            "city": "Austin",
            "region": "Texas",
        },
    )
    pc_url = f"https://proxycheck.io/v2/{ip}?vpn=1&asn=1&risk=1"
    if proxycheck_api_key:
        pc_url += f"&key={proxycheck_api_key}"
    transport.set_json_handler(
        "GET",
        pc_url,
        {
            "status": "ok",
            ip: {
                "provider": "Charter Communications",
                "asn": "AS20115",
                "city": "Austin",
                "region": "Texas",
                "isocode": "US",
                "proxy": "no",
                "type": "Residential",
                "risk": 3,
                "devices": {"address": 1, "subnet": 5},
            },
        },
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{ip}",
        lambda _req: HttpResponse(
            status_code=200,
            text='<pre>{"score": "4", "risk": "low", "is_blacklisted_external": false}</pre>',
        ),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{ip}",
        {"port43": "whois.arin.net", "name": "CHARTER-NET", "country": "US"},
    )
    return pc_url


@pytest.mark.asyncio
async def test_proxycheck_api_key_forwarded_without_logging_or_exposing_secret(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=2_000.0)
    _stub_provider_locations(transport)

    existing = _make_proxy_entry("cid-pc-check", auth_token="tokPcCheck")
    current_clients: list[dict] = [existing]
    _stub_session(transport, clients=current_clients)
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(current_clients)}),
        ),
    )
    transport.set_handler(
        "POST",
        f"{API_BASE}/network/remove-client",
        lambda _req: HttpResponse(status_code=200, text="{}"),
    )

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        entry = _make_proxy_entry("cid-pc-hunt", auth_token="tokPcHunt")
        current_clients[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)

    expected_pc_url = _stub_clean_residential_exit(
        transport,
        ip="73.88.14.99",
        proxycheck_api_key=FAKE_PROXYCHECK_KEY,
    )

    # Also verify transport error URL sanitizer strips query string secrets.
    sanitized = sanitize_url_for_error(expected_pc_url)
    assert FAKE_PROXYCHECK_KEY not in sanitized
    assert sanitized == "https://proxycheck.io/v2/73.88.14.99"

    settings = Settings.from_env({"PROXYCHECK_API_KEY": FAKE_PROXYCHECK_KEY})
    app = create_app(transport=transport, clock=clock, settings=settings)

    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
            check_resp = await client.post("/api/proxy/check")
            assert check_resp.status_code == 200
            assert check_resp.json()["report"]["passed"] is True

            hunt_task = asyncio.create_task(
                client.post(
                    "/api/hunts",
                    json={"country_code": "US", "max_rolls": 2, "confirm_replace": True},
                )
            )
            for _ in range(4):
                await asyncio.sleep(0)
                if hunt_task.done():
                    break
                await clock.advance(6.0)
            hunt_resp = await hunt_task
            assert hunt_resp.status_code == 200

    # Both inspect and hunt forwarded PROXYCHECK_API_KEY on proxycheck.io outbound requests.
    pc_requests = transport.requests_for("GET", expected_pc_url)
    assert len(pc_requests) == 2

    # Key never leaked in API responses or logs.
    assert FAKE_PROXYCHECK_KEY not in check_resp.text
    assert FAKE_PROXYCHECK_KEY not in hunt_resp.text
    for rec in caplog.records:
        assert FAKE_PROXYCHECK_KEY not in rec.getMessage()


async def _wait_for_sleepers(clock: FakeClock, expected_min: int) -> None:
    for _ in range(80):
        if len(clock._waiters) >= expected_min:  # noqa: SLF001
            return
        await asyncio.sleep(0)


def _stub_multi_session_hunt_env(
    transport: FakeOutboundTransport,
    *,
    clean_ip: str = "73.88.14.21",
) -> None:
    _stub_provider_locations(transport)
    seq = 0

    def _handle_code_login(_req: RecordedRequest) -> HttpResponse:
        nonlocal seq
        seq += 1
        return HttpResponse(status_code=200, text=json.dumps({"by_jwt": f"{FAKE_JWT}-{seq}"}))

    transport.set_handler("POST", f"{API_BASE}/auth/code-login", _handle_code_login)
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/sessions",
        {
            "current_session_id": FAKE_UPSTREAM_SESSION_ID,
            "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
        },
    )
    proxies_by_auth: dict[str, list[dict]] = {}

    def _handle_list_proxies(req: RecordedRequest) -> HttpResponse:
        auth = req.headers.get("Authorization", "")
        return HttpResponse(
            status_code=200,
            text=json.dumps({"clients": list(proxies_by_auth.get(auth, []))}),
        )

    def _handle_remove(req: RecordedRequest) -> HttpResponse:
        auth = req.headers.get("Authorization", "")
        cid = (req.json_body or {}).get("client_id")
        proxies_by_auth[auth] = [
            c for c in proxies_by_auth.get(auth, []) if c["client_id"] != cid
        ]
        return HttpResponse(status_code=200, text="{}")

    create_seq = 0

    def _handle_create(req: RecordedRequest) -> HttpResponse:
        nonlocal create_seq
        create_seq += 1
        auth = req.headers.get("Authorization", "")
        entry = _make_proxy_entry(f"cid-dyn-{create_seq}", auth_token=f"tokDyn{create_seq}")
        proxies_by_auth[auth] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("GET", f"{API_BASE}/network/proxies", _handle_list_proxies)
    transport.set_handler("POST", f"{API_BASE}/network/remove-client", _handle_remove)
    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})
    _stub_clean_residential_exit(transport, ip=clean_ip)


@pytest.mark.asyncio
async def test_per_ip_limit_ignores_spoofed_cf_connecting_ip_when_trust_disabled() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=10_000.0)
    _stub_multi_session_hunt_env(transport)

    settings = Settings.from_env(
        {
            "MAX_CONCURRENT_HUNTS_PER_IP": "1",
            "MAX_CONCURRENT_HUNTS_GLOBAL": "10",
            "TRUST_CF_CONNECTING_IP": "false",
        }
    )
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("172.16.0.2", 50001)),
            base_url="http://testserver",
        ) as client_same_peer_a,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("172.16.0.2", 50002)),
            base_url="http://testserver",
        ) as client_same_peer_b,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("198.51.100.30", 50003)),
            base_url="http://testserver",
        ) as client_other_peer,
    ):
        await client_same_peer_a.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        await client_same_peer_b.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        await client_other_peer.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

        # Start Hunt A from peer 172.16.0.2 with spoofed CF-Connecting-IP 203.0.113.10.
        hunt_a = asyncio.create_task(
            client_same_peer_a.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.10"},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)
        assert not hunt_a.done()

        # Hunt B from SAME peer 172.16.0.2 spoofing a DIFFERENT CF-Connecting-IP must be blocked!
        blocked_b = await asyncio.wait_for(
            client_same_peer_b.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.20"},
                json={"country_code": "US", "max_rolls": 2},
            ),
            timeout=2.0,
        )
        assert blocked_b.status_code == 429
        assert blocked_b.headers["content-type"].startswith("application/json")
        assert blocked_b.json()["error_code"] == "CONCURRENT_HUNT_IP_LIMIT"

        # Hunt C from a DIFFERENT peer IP (198.51.100.30) must be allowed concurrently!
        hunt_c = asyncio.create_task(
            client_other_peer.post(
                "/api/hunts",
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=4)
        assert not hunt_c.done()

        # Complete both active Hunts -> slots must be released.
        await clock.advance(6.0)
        resp_a = await hunt_a
        resp_c = await hunt_c
        assert resp_a.status_code == 200
        assert "event: hunt_succeeded" in resp_a.text
        assert resp_c.status_code == 200
        assert "event: hunt_succeeded" in resp_c.text

        # Now peer 172.16.0.2 can start another Hunt immediately.
        hunt_b_retry = asyncio.create_task(
            client_same_peer_b.post(
                "/api/hunts",
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)
        await clock.advance(6.0)
        resp_b_retry = await hunt_b_retry
        assert resp_b_retry.status_code == 200
        assert "event: hunt_succeeded" in resp_b_retry.text


@pytest.mark.asyncio
async def test_per_ip_limit_isolates_visitors_via_cf_connecting_ip_when_trust_enabled() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=11_000.0)
    _stub_multi_session_hunt_env(transport)

    settings = Settings.from_env(
        {
            "MAX_CONCURRENT_HUNTS_PER_IP": "1",
            "MAX_CONCURRENT_HUNTS_GLOBAL": "10",
            "TRUST_CF_CONNECTING_IP": "true",
        }
    )
    app = create_app(transport=transport, clock=clock, settings=settings)

    proxy_peer = ("172.16.0.2", 44321)
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=proxy_peer),
            base_url="http://testserver",
        ) as visitor_a1,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=proxy_peer),
            base_url="http://testserver",
        ) as visitor_a2,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=proxy_peer),
            base_url="http://testserver",
        ) as visitor_b,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=proxy_peer),
            base_url="http://testserver",
        ) as visitor_blank_cf,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=proxy_peer),
            base_url="http://testserver",
        ) as visitor_missing_cf,
    ):
        for client in (visitor_a1, visitor_a2, visitor_b, visitor_blank_cf, visitor_missing_cf):
            await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

        # Visitor A1 (CF-Connecting-IP: 203.0.113.10) starts Hunt.
        hunt_a1 = asyncio.create_task(
            visitor_a1.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.10"},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)

        # Visitor A2 with SAME CF-Connecting-IP is blocked with 429 CONCURRENT_HUNT_IP_LIMIT.
        blocked_a2 = await asyncio.wait_for(
            visitor_a2.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.10"},
                json={"country_code": "US", "max_rolls": 2},
            ),
            timeout=2.0,
        )
        assert blocked_a2.status_code == 429
        assert blocked_a2.json()["error_code"] == "CONCURRENT_HUNT_IP_LIMIT"

        # Visitor B behind SAME reverse-proxy peer IP with DIFFERENT CF-Connecting-IP succeeds!
        hunt_b = asyncio.create_task(
            visitor_b.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.20"},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=4)

        # Blank CF-Connecting-IP falls back to peer address (172.16.0.2), separate from CF IPs.
        hunt_blank = asyncio.create_task(
            visitor_blank_cf.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "   "},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=6)

        # Missing CF-Connecting-IP also resolves to peer 172.16.0.2 -> blocked by blank_cf's slot!
        blocked_missing = await asyncio.wait_for(
            visitor_missing_cf.post(
                "/api/hunts",
                json={"country_code": "US", "max_rolls": 2},
            ),
            timeout=2.0,
        )
        assert blocked_missing.status_code == 429
        assert blocked_missing.json()["error_code"] == "CONCURRENT_HUNT_IP_LIMIT"

        # Finish all active Hunts cleanly.
        await clock.advance(6.0)
        for task in (hunt_a1, hunt_b, hunt_blank):
            resp = await task
            assert resp.status_code == 200
            assert "event: hunt_succeeded" in resp.text


@pytest.mark.asyncio
async def test_global_concurrency_limit_blocks_excess_hunts_across_distinct_ips() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=12_000.0)
    _stub_multi_session_hunt_env(transport)

    settings = Settings.from_env(
        {
            "MAX_CONCURRENT_HUNTS_PER_IP": "2",
            "MAX_CONCURRENT_HUNTS_GLOBAL": "2",
            "TRUST_CF_CONNECTING_IP": "true",
        }
    )
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("172.16.0.2", 10001)),
            base_url="http://testserver",
        ) as c1,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("172.16.0.2", 10002)),
            base_url="http://testserver",
        ) as c2,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("172.16.0.2", 10003)),
            base_url="http://testserver",
        ) as c3,
    ):
        for client in (c1, c2, c3):
            await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

        hunt_1 = asyncio.create_task(
            c1.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.1"},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)

        hunt_2 = asyncio.create_task(
            c2.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.2"},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=4)

        # Third distinct IP hits global cap of 2 -> 429 CONCURRENT_HUNT_GLOBAL_LIMIT.
        blocked_3 = await asyncio.wait_for(
            c3.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.3"},
                json={"country_code": "US", "max_rolls": 2},
            ),
            timeout=2.0,
        )
        assert blocked_3.status_code == 429
        assert blocked_3.headers["content-type"].startswith("application/json")
        assert blocked_3.json()["error_code"] == "CONCURRENT_HUNT_GLOBAL_LIMIT"

        # Complete Hunts 1 & 2 -> global slots released -> Visitor 3 succeeds!
        await clock.advance(6.0)
        assert (await hunt_1).status_code == 200
        assert (await hunt_2).status_code == 200

        hunt_3 = asyncio.create_task(
            c3.post(
                "/api/hunts",
                headers={"CF-Connecting-IP": "203.0.113.3"},
                json={"country_code": "US", "max_rolls": 2},
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)
        await clock.advance(6.0)
        resp_3 = await hunt_3
        assert resp_3.status_code == 200
        assert "event: hunt_succeeded" in resp_3.text


@pytest.mark.asyncio
async def test_concurrency_slot_released_on_cancel_exhaustion_error_and_disconnect() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=13_000.0)
    _stub_provider_locations(transport)

    mode = "rate_limit"
    current_clients: list[dict] = []
    create_seq = 0

    transport.set_json_handler("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.set_json_handler(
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
            status_code=200, text=json.dumps({"clients": list(current_clients)})
        ),
    )

    def _handle_remove(req: RecordedRequest) -> HttpResponse:
        cid = (req.json_body or {}).get("client_id")
        current_clients[:] = [c for c in current_clients if c["client_id"] != cid]
        return HttpResponse(status_code=200, text="{}")

    def _handle_create(_req: RecordedRequest) -> HttpResponse:
        nonlocal create_seq
        if mode == "rate_limit":
            return HttpResponse(status_code=429, text='{"error": {"message": "a minute"}}')
        if mode == "crash":
            raise RuntimeError("simulated unexpected failure inside Hunt")
        create_seq += 1
        entry = _make_proxy_entry(f"cid-rel-{create_seq}", auth_token=f"tokRel{create_seq}")
        current_clients[:] = [entry]
        return HttpResponse(status_code=200, text=json.dumps({"client_id": entry["client_id"]}))

    transport.set_handler("POST", f"{API_BASE}/network/remove-client", _handle_remove)
    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

    res_ip = "73.88.14.21"
    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda _req: HttpResponse(status_code=200, text=f"{res_ip}\n"),
        )

    def _handle_ippure(_req: RecordedRequest) -> HttpResponse:
        return HttpResponse(
            status_code=200,
            text=json.dumps(
                {
                    "ip": res_ip,
                    "isResidential": mode == "succeed",
                    "isBroadcast": False,
                    "fraudScore": 10,
                    "countryCode": "US",
                    "asOrganization": "Charter Communications",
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

    settings = Settings.from_env(
        {
            "MAX_CONCURRENT_HUNTS_PER_IP": "1",
            "MAX_CONCURRENT_HUNTS_GLOBAL": "1",
            "MAX_ROLLS_HARD_LIMIT": "4",
        }
    )
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("198.51.100.77", 45000)),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

        # 0. Pre-stream 422 MAX_ROLLS_EXCEEDED never acquires/leaks a slot.
        too_many = await client.post(
            "/api/hunts",
            json={"country_code": "US", "max_rolls": 5},
        )
        assert too_many.status_code == 422
        assert too_many.json()["error_code"] == "MAX_ROLLS_EXCEEDED"

        # 1. Cancellation mid-cooldown releases slot.
        mode = "rate_limit"
        cancel_hunt = asyncio.create_task(
            client.post("/api/hunts", json={"country_code": "US", "max_rolls": 2})
        )
        await _wait_for_sleepers(clock, expected_min=2)
        cancel_resp = await client.post("/api/hunts/cancel")
        assert cancel_resp.status_code == 200
        assert cancel_resp.json() == {"cancelled": True}
        cancelled_stream = await asyncio.wait_for(cancel_hunt, timeout=2.0)
        assert "event: hunt_cancelled" in cancelled_stream.text

        # 2. Exhaustion releases slot.
        mode = "exhaust"
        exhaust_hunt = asyncio.create_task(
            client.post("/api/hunts", json={"country_code": "US", "max_rolls": 1})
        )
        await _wait_for_sleepers(clock, expected_min=2)
        await clock.advance(6.0)
        exhausted_stream = await exhaust_hunt
        assert "event: hunt_exhausted" in exhausted_stream.text

        # 3. Unexpected exception inside Hunt emits hunt_error and releases slot.
        mode = "crash"
        error_stream = await client.post(
            "/api/hunts",
            json={"country_code": "US", "max_rolls": 1, "confirm_replace": True},
        )
        assert error_stream.status_code == 200
        assert "event: hunt_error" in error_stream.text

        # 4. Client SSE disconnect mid-warmup releases slot (driven via raw ASGI disconnect).
        mode = "succeed"
        cookie_val = client.cookies.get("urnetwork_session")
        assert cookie_val
        disconnect_event = asyncio.Event()
        body_sent = False

        async def _receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {
                    "type": "http.request",
                    "body": json.dumps(
                        {"country_code": "US", "max_rolls": 4, "confirm_replace": True}
                    ).encode(),
                    "more_body": False,
                }
            await disconnect_event.wait()
            return {"type": "http.disconnect"}

        async def _send(_message):
            return None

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
            "client": ("198.51.100.77", 45000),
            "server": ("testserver", 80),
        }
        asgi_task = asyncio.create_task(app(scope, _receive, _send))
        await _wait_for_sleepers(clock, expected_min=2)
        assert not asgi_task.done()

        # While connected, a second Hunt from the same IP is blocked with 429.
        blocked_during = await asyncio.wait_for(
            client.post(
                "/api/hunts",
                json={"country_code": "US", "max_rolls": 4, "confirm_replace": True},
            ),
            timeout=2.0,
        )
        assert blocked_during.status_code == 429
        assert blocked_during.json()["error_code"] == "CONCURRENT_HUNT_IP_LIMIT"

        # Simulate client closing SSE stream -> slot must be released immediately.
        disconnect_event.set()
        await asyncio.wait_for(asgi_task, timeout=2.0)

        # 5. Final Hunt (omitting max_rolls -> uses clamped default 4) succeeds!
        final_hunt = asyncio.create_task(
            client.post(
                "/api/hunts",
                json={"country_code": "US", "confirm_replace": True},
            )
        )
        await _wait_for_sleepers(clock, expected_min=2)
        await clock.advance(6.0)
        final_resp = await final_hunt
        assert final_resp.status_code == 200
        assert '"max_rolls": 4' in final_resp.text
        assert "event: hunt_succeeded" in final_resp.text


