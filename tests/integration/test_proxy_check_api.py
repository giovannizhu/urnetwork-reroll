"""High-seam integration tests for Ticket #3: POST /api/proxy/check & ScreeningPipeline."""

from __future__ import annotations

import logging

import httpx
import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport
from urnetwork_reroll.config import Settings
from urnetwork_reroll.core.boundaries import HttpResponse, TransportError
from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL
from urnetwork_reroll.web.app import create_app

API_BASE = "https://api.bringyour.com"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.ticket3-secret-jwt.sig"
FAKE_AUTH_CODE = "UR-CHECK-AUTH-CODE-999"
FAKE_UPSTREAM_SESSION_ID = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
CLEAN_IP = "73.88.14.21"


def _make_proxy_entry(
    client_id: str,
    *,
    description: str = "HTTPS proxy · United States",
    auth_token: str = "tokCheck",
    proxy_host: str = "us.proxy.ur.io",
    https_port: int = 443,
    http_port: int = 7172,
    include_https_url: bool = True,
) -> dict:
    proxy_client: dict = {
        "client_id": client_id,
        "proxy_id": f"proxy-{client_id}",
        "auth_token": auth_token,
        "proxy_host": proxy_host,
        "http_proxy_port": http_port,
        "https_proxy_port": https_port,
        "create_time": "2026-12-18T11:00:00Z",
    }
    if include_https_url:
        proxy_client["https_proxy_url"] = f"https://{auth_token.lower()}.{proxy_host}:{https_port}"
    return {
        "client_id": client_id,
        "description": description,
        "device_spec": "resident proxy",
        "create_time": "2026-12-18T11:00:00Z",
        "proxy_client": proxy_client,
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


def _stub_exit_endpoints(
    transport: FakeOutboundTransport,
    *,
    echo_ips: list[str] | None = None,
    ip: str = CLEAN_IP,
    ippure_payload: dict | None = None,
    proxycheck_payload: dict | None = None,
    proxycheck_status: int = 200,
    proxycheck_key: str | None = None,
    scamalytics_html: str | None = None,
    scamalytics_status: int = 200,
    rdap_payload: dict | None = None,
    rdap_status: int = 200,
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
            "fraudScore": 14,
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
                "type": "Business",
                "risk": 12,
                "devices": {"address": 0, "subnet": 6},
            },
        },
        status_code=proxycheck_status,
    )

    default_scam = (
        f'<pre>{{"ip": "{ip}", "score": "11", "risk": "low",'
        ' "is_blacklisted_external": false}</pre>'
    )
    body = scamalytics_html if scamalytics_html is not None else default_scam
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{ip}",
        lambda _req, b=body, s=scamalytics_status: HttpResponse(status_code=s, text=b),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{ip}",
        rdap_payload
        if rdap_payload is not None
        else {"port43": "whois.arin.net", "name": "CHARTER-NET", "country": "US"},
        status_code=rdap_status,
    )


@pytest.mark.asyncio
async def test_check_current_proxy_clean_residential_pass_is_non_destructive(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_pc_key = "secret-proxycheck-key-123"
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_session(transport, clients=[_make_proxy_entry("cid-res-1")])
    _stub_exit_endpoints(transport, proxycheck_key=secret_pc_key)

    app = create_app(
        transport=transport,
        clock=clock,
        settings=Settings(proxycheck_api_key=secret_pc_key),
    )

    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
            assert connect.status_code == 200

            check = await client.post("/api/proxy/check")

    assert check.status_code == 200
    body = check.json()
    assert body["proxy"]["client_id"] == "cid-res-1"
    assert body["proxy"]["https_proxy_url"] == "https://tokcheck.us.proxy.ur.io:443"

    report = body["report"]
    assert report["passed"] is True
    assert report["degraded"] is False
    assert report["exit_drift"] is False
    assert report["ip"] == CLEAN_IP
    assert report["isp"] == "Charter Communications"
    assert report["asn"] == "AS20115"
    assert report["country_code"] == "US"
    assert report["stages"]["single_exit"]["status"] == "pass"
    assert report["stages"]["ippure"]["status"] == "pass"
    assert report["stages"]["proxycheck"]["status"] == "pass"
    assert report["stages"]["scamalytics"]["status"] == "info"
    assert report["stages"]["rdap"]["status"] == "info"
    assert report["diagnostics"]["ippure_fraud_score"] == 14
    assert report["diagnostics"]["proxycheck_devices_address"] == 0
    assert report["diagnostics"]["proxycheck_devices_subnet"] == 6
    assert report["diagnostics"]["scamalytics_score"] == 11
    assert report["diagnostics"]["scamalytics_risk"] == "low"
    assert report["diagnostics"]["rdap_port43"] == "whois.arin.net"

    # Non-destructive guarantee: never removes or creates proxies.
    assert transport.requests_for("POST", f"{API_BASE}/network/remove-client") == []
    assert transport.requests_for("POST", f"{API_BASE}/network/auth-client") == []

    # Proxied checks used https_proxy_url; direct checks used no proxy.
    expected_proxy = "https://tokcheck.us.proxy.ur.io:443"
    for url in ECHO_URLS:
        assert transport.requests_for("GET", url)[0].proxy_url == expected_proxy
    assert transport.requests_for("GET", IPPURE_URL)[0].proxy_url == expected_proxy
    rdap_url = f"https://rdap.arin.net/registry/ip/{CLEAN_IP}"
    assert transport.requests_for("GET", rdap_url)[0].follow_redirects is True

    # No secrets leaked.
    assert FAKE_JWT not in check.text
    assert secret_pc_key not in check.text
    for rec in caplog.records:
        assert FAKE_JWT not in rec.getMessage()
        assert secret_pc_key not in rec.getMessage()


@pytest.mark.asyncio
async def test_check_current_proxy_falls_back_to_http_basic_when_https_url_absent() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_session(
        transport,
        clients=[
            _make_proxy_entry(
                "cid-basic",
                auth_token="tokBasic",
                proxy_host="us.proxy.ur.io",
                http_port=7172,
                include_https_url=False,
            )
        ],
    )
    _stub_exit_endpoints(transport)

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        check = await client.post("/api/proxy/check")

    assert check.status_code == 200
    assert check.json()["report"]["passed"] is True
    expected_basic = "http://tokBasic:@us.proxy.ur.io:7172"
    for url in ECHO_URLS:
        assert transport.requests_for("GET", url)[0].proxy_url == expected_basic
    assert transport.requests_for("GET", IPPURE_URL)[0].proxy_url == expected_basic


@pytest.mark.asyncio
async def test_check_current_proxy_exit_drift_still_collects_full_diagnostics() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_session(transport, clients=[_make_proxy_entry("cid-drift")])
    _stub_exit_endpoints(
        transport,
        echo_ips=["73.88.14.21", "73.88.14.21", "185.199.108.5", "73.88.14.21", "73.88.14.21"],
        ip="73.88.14.21",
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        check = await client.post("/api/proxy/check")

    assert check.status_code == 200
    report = check.json()["report"]
    assert report["passed"] is False
    assert report["exit_drift"] is True
    assert report["observed_ips"] == ["73.88.14.21", "185.199.108.5"]
    assert report["stages"]["single_exit"]["status"] == "fail"
    assert report["stages"]["single_exit"]["reason"] == "multi_exit"
    expected_stages = {"single_exit", "ippure", "proxycheck", "scamalytics", "rdap"}
    assert set(report["stages"].keys()) == expected_stages
    assert report["diagnostics"]["scamalytics_score"] == 11
    assert report["diagnostics"]["rdap_port43"] == "whois.arin.net"
    assert transport.requests_for("POST", f"{API_BASE}/network/remove-client") == []


@pytest.mark.asyncio
async def test_check_current_proxy_non_residential_hosting_returns_all_diagnostics() -> None:
    hosting_ip = "45.83.220.55"
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_session(transport, clients=[_make_proxy_entry("cid-hosting")])
    _stub_exit_endpoints(
        transport,
        ip=hosting_ip,
        ippure_payload={
            "ip": hosting_ip,
            "isResidential": False,
            "isBroadcast": False,
            "fraudScore": 82,
            "countryCode": "US",
            "asOrganization": "RAVNIX LLC",
        },
        proxycheck_payload={
            "status": "ok",
            hosting_ip: {
                "provider": "RAVNIX LLC",
                "asn": "AS99999",
                "city": "Ashburn",
                "region": "Virginia",
                "isocode": "US",
                "proxy": "yes",
                "type": "Business",
                "risk": 75,
                "devices": {"address": 12, "subnet": 400},
            },
        },
        scamalytics_html=(
            '<pre>{"score": "88", "risk": "high", "is_blacklisted_external": true}</pre>'
        ),
        rdap_payload={"port43": "whois.ripe.net"},
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        check = await client.post("/api/proxy/check", json={"target_country": "US"})

    assert check.status_code == 200
    report = check.json()["report"]
    assert report["passed"] is False
    assert report["stages"]["single_exit"]["status"] == "pass"
    assert report["stages"]["ippure"]["status"] == "fail"
    assert report["stages"]["proxycheck"]["status"] == "fail"
    assert report["stages"]["scamalytics"]["status"] == "info"
    assert report["stages"]["rdap"]["status"] == "info"
    assert report["diagnostics"]["ippure_fraud_score"] == 82
    assert report["diagnostics"]["proxycheck_risk"] == 75
    assert report["diagnostics"]["scamalytics_score"] == 88
    assert report["diagnostics"]["scamalytics_blacklisted"] is True
    assert report["diagnostics"]["rdap_port43"] == "whois.ripe.net"


@pytest.mark.asyncio
async def test_check_current_proxy_degraded_proxycheck_and_unavailable_enrichers() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_session(transport, clients=[_make_proxy_entry("cid-degraded")])
    _stub_exit_endpoints(
        transport,
        proxycheck_payload={"status": "denied", "message": "daily quota exceeded"},
        proxycheck_status=429,
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{CLEAN_IP}",
        lambda _req: TransportError("scamalytics down"),
    )
    transport.set_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{CLEAN_IP}",
        lambda _req: HttpResponse(status_code=500, text="error"),
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        check = await client.post("/api/proxy/check")

    assert check.status_code == 200
    report = check.json()["report"]
    assert report["passed"] is True
    assert report["degraded"] is True
    assert report["stages"]["proxycheck"]["status"] == "degraded"
    assert report["stages"]["scamalytics"]["status"] == "error"
    assert report["stages"]["rdap"]["status"] == "error"


@pytest.mark.asyncio
async def test_check_current_proxy_error_states_unauthenticated_missing_and_pro_multi() -> None:
    # 1. Unauthenticated -> 401 SESSION_EXPIRED
    t1 = FakeOutboundTransport()
    app1 = create_app(transport=t1, clock=FakeClock(), settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app1),
        base_url="http://testserver",
    ) as client:
        unauth = await client.post("/api/proxy/check")
    assert unauth.status_code == 401
    assert unauth.json()["error_code"] == "SESSION_EXPIRED"

    # 2. Connected with 0 Proxies -> 404 NO_ACTIVE_PROXY
    t2 = FakeOutboundTransport()
    _stub_session(t2, clients=[])
    app2 = create_app(transport=t2, clock=FakeClock(), settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app2),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        no_proxy = await client.post("/api/proxy/check")
    assert no_proxy.status_code == 404
    assert no_proxy.json()["error_code"] == "NO_ACTIVE_PROXY"

    # 3. Connected with >1 Proxies (Pro) -> 409 PRO_MULTI_PROXY_UNSUPPORTED
    t3 = FakeOutboundTransport()
    _stub_session(
        t3,
        clients=[_make_proxy_entry("cid-1"), _make_proxy_entry("cid-2", auth_token="tok2")],
    )
    app3 = create_app(transport=t3, clock=FakeClock(), settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app3),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        pro_block = await client.post("/api/proxy/check")
    assert pro_block.status_code == 409
    assert pro_block.json()["error_code"] == "PRO_MULTI_PROXY_UNSUPPORTED"

    # 4. Idle-expired Session via Clock -> 401 SESSION_EXPIRED + upstream revoke
    t4 = FakeOutboundTransport()
    clock4 = FakeClock(start=1_000.0)
    _stub_session(t4, clients=[_make_proxy_entry("cid-1")])
    app4 = create_app(transport=t4, clock=clock4, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app4),
        base_url="http://testserver",
    ) as client:
        await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        await clock4.advance(901.0)
        expired = await client.post("/api/proxy/check")
    assert expired.status_code == 401
    assert expired.json()["error_code"] == "SESSION_EXPIRED"
    assert len(t4.requests_for("POST", f"{API_BASE}/network/revoke-session")) == 1
