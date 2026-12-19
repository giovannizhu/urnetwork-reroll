"""High-seam integration tests for Ticket #2: Auth Code Session, Proxy overview & revocation."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

import httpx
import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport
from urnetwork_reroll.config import Settings
from urnetwork_reroll.core.boundaries import HttpResponse, TransportError
from urnetwork_reroll.web.app import create_app

API_BASE = "https://api.bringyour.com"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.fake-secret-jwt-payload.sig"
FAKE_AUTH_CODE = "UR-ONE-TIME-CODE-123456"
FAKE_UPSTREAM_SESSION_ID = "11111111-2222-4333-8444-555555555555"


def _make_proxy_entry(
    client_id: str,
    *,
    description: str = "HTTPS proxy · United States",
    auth_token: str = "tok123",
    proxy_host: str = "us.proxy.ur.io",
    https_port: int = 443,
    http_port: int = 7172,
    create_time: str = "2026-12-18T10:00:00Z",
) -> dict:
    return {
        "client_id": client_id,
        "description": description,
        "device_spec": "resident proxy",
        "create_time": create_time,
        "proxy_client": {
            "client_id": client_id,
            "proxy_id": f"proxy-{client_id}",
            "https_proxy_url": f"https://{auth_token.lower()}.{proxy_host}:{https_port}",
            "auth_token": auth_token,
            "proxy_host": proxy_host,
            "http_proxy_port": http_port,
            "https_proxy_port": https_port,
            "create_time": create_time,
        },
    }


def _stub_valid_connect(
    transport: FakeOutboundTransport,
    *,
    clients: list[dict] | None = None,
    jwt: str = FAKE_JWT,
    session_id: str | None = FAKE_UPSTREAM_SESSION_ID,
) -> None:
    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": jwt})
    if session_id is not None:
        transport.enqueue_json(
            "GET",
            f"{API_BASE}/network/sessions",
            {
                "current_session_id": session_id,
                "sessions": [{"session_id": session_id, "current": True}],
            },
        )
    else:
        transport.enqueue_json("GET", f"{API_BASE}/network/sessions", {"sessions": []})
    transport.set_json_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        {"clients": clients if clients is not None else []},
    )
    transport.set_json_handler(
        "POST",
        f"{API_BASE}/network/revoke-session",
        {"status": "revoked"},
    )


@pytest.mark.asyncio
async def test_connect_valid_auth_code_zero_proxies_sets_httponly_cookie_and_hides_jwt(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(transport, clients=[])

    app = create_app(transport=transport, clock=clock, settings=Settings())

    with caplog.at_level(logging.DEBUG):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            resp = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is True
    assert body["proxy_count"] == 0
    assert body["proxies"] == []
    assert body["pro_multi_proxy_blocked"] is False
    assert body["limits"]["session_idle_timeout_seconds"] == 900

    set_cookie = resp.headers.get("set-cookie", "")
    assert "urnetwork_session=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()
    assert "secure" not in set_cookie.lower()
    assert FAKE_JWT not in set_cookie
    assert FAKE_JWT not in resp.text
    assert FAKE_AUTH_CODE not in resp.text

    for record in caplog.records:
        msg = record.getMessage()
        assert FAKE_JWT not in msg
        assert FAKE_AUTH_CODE not in msg

    login_reqs = transport.requests_for("POST", f"{API_BASE}/auth/code-login")
    assert len(login_reqs) == 1
    assert login_reqs[0].json_body["auth_code"] == FAKE_AUTH_CODE
    parsed_req_id = uuid.UUID(login_reqs[0].json_body["request_id"])
    assert parsed_req_id.version == 4
    assert login_reqs[0].follow_redirects is True


@pytest.mark.asyncio
async def test_cookie_secure_flag_enabled_behind_https_forwarded_proto() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(transport, clients=[])

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post(
            "/api/sessions",
            json={"auth_code": FAKE_AUTH_CODE},
            headers={"X-Forwarded-Proto": "https"},
        )

    assert resp.status_code == 200
    set_cookie = resp.headers.get("set-cookie", "")
    assert "secure" in set_cookie.lower()
    assert "httponly" in set_cookie.lower()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("upstream_status", "upstream_payload", "expected_status", "expected_code"),
    [
        (401, {"error": {"message": "invalid or expired code"}}, 401, "INVALID_AUTH_CODE"),
        (200, {"error": {"message": "code already used"}}, 401, "INVALID_AUTH_CODE"),
        (409, {"code": "request_id_conflict", "message": "conflict"}, 409, "AUTH_CODE_CONFLICT"),
        (
            409,
            {"error": {"code": "session_limit_reached", "message": "too many sessions"}},
            409,
            "SESSION_LIMIT_REACHED",
        ),
        (503, {"message": "service unavailable"}, 502, "UPSTREAM_ERROR"),
    ],
)
async def test_connect_auth_code_error_mapping(
    upstream_status: int,
    upstream_payload: dict,
    expected_status: int,
    expected_code: str,
) -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    transport.enqueue_json(
        "POST",
        f"{API_BASE}/auth/code-login",
        upstream_payload,
        status_code=upstream_status,
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

    assert resp.status_code == expected_status
    body = resp.json()
    assert body["error_code"] == expected_code
    assert body["message"]
    assert "urnetwork_session=" not in resp.headers.get("set-cookie", "")
    assert FAKE_AUTH_CODE not in resp.text


@pytest.mark.asyncio
async def test_connect_blank_auth_code_returns_400_without_calling_upstream() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    app = create_app(transport=transport, clock=clock, settings=Settings())

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/sessions", json={"auth_code": "   "})

    assert resp.status_code == 400
    assert resp.json()["error_code"] == "INVALID_AUTH_CODE"
    assert transport.requests == []


@pytest.mark.asyncio
async def test_connect_revokes_redeemed_session_if_initial_proxy_list_fails() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {"current_session_id": FAKE_UPSTREAM_SESSION_ID},
    )
    transport.enqueue(
        "GET",
        f"{API_BASE}/network/proxies",
        TransportError("network timeout"),
    )
    transport.set_json_handler(
        "POST",
        f"{API_BASE}/network/revoke-session",
        {"status": "revoked"},
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

    assert resp.status_code == 502
    assert resp.json()["error_code"] == "UPSTREAM_ERROR"
    assert app.state.sessions.active_count() == 0
    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID


@pytest.mark.asyncio
async def test_single_proxy_overview_ignores_non_proxy_clients_and_persists_refresh() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    proxy_entry = _make_proxy_entry("cid-1", description="HTTPS proxy · United States")
    non_proxy_entry = {"client_id": "cid-device", "description": "iPhone", "proxy_client": None}
    _stub_valid_connect(transport, clients=[non_proxy_entry, proxy_entry])

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        unauth = await client.get("/api/sessions/current")
        assert unauth.status_code == 200
        assert unauth.json()["connected"] is False
        assert unauth.json()["proxy_count"] == 0

        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200
        data = connect.json()
        assert data["connected"] is True
        assert data["proxy_count"] == 1
        assert data["pro_multi_proxy_blocked"] is False
        assert data["proxies"][0]["client_id"] == "cid-1"
        assert data["proxies"][0]["https_proxy_url"] == "https://tok123.us.proxy.ur.io:443"
        assert data["proxies"][0]["http_basic_url"] == "http://tok123:@us.proxy.ur.io:7172"
        assert "curl -x https://tok123.us.proxy.ur.io:443" in data["proxies"][0]["curl_command"]

        # Simulate page refresh with stored HttpOnly cookie.
        refresh = await client.get("/api/sessions/current")
        assert refresh.status_code == 200
        refreshed = refresh.json()
        assert refreshed["connected"] is True
        assert refreshed["proxy_count"] == 1
        assert refreshed["proxies"][0]["client_id"] == "cid-1"
        assert FAKE_JWT not in refresh.text


@pytest.mark.asyncio
async def test_pro_multi_proxy_state_blocks_automatic_replacement() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(
        transport,
        clients=[
            _make_proxy_entry("cid-1", description="HTTPS proxy · US"),
            _make_proxy_entry("cid-2", description="HTTPS proxy · JP", auth_token="tok456"),
        ],
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})

    assert resp.status_code == 200
    body = resp.json()
    assert body["connected"] is True
    assert body["proxy_count"] == 2
    assert body["pro_multi_proxy_blocked"] is True
    assert [p["client_id"] for p in body["proxies"]] == ["cid-1", "cid-2"]


@pytest.mark.asyncio
async def test_explicit_revoke_and_idempotent_cleanup() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(transport, clients=[])

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200
        assert app.state.sessions.active_count() == 1

        revoke = await client.post("/api/sessions/revoke")
        assert revoke.status_code == 200
        assert revoke.json() == {"revoked": True}
        assert app.state.sessions.active_count() == 0

        # Idempotent second call does not trigger a second upstream revoke.
        revoke_again = await client.post("/api/sessions/revoke")
        assert revoke_again.status_code == 200
        assert revoke_again.json() == {"revoked": True}

        after = await client.get("/api/sessions/current")
        assert after.status_code == 200
        assert after.json()["connected"] is False

    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].headers["Authorization"] == f"Bearer {FAKE_JWT}"
    assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID
    op_id = uuid.UUID(revoke_reqs[0].json_body["operation_id"])
    assert op_id.version == 4


@pytest.mark.asyncio
async def test_unload_beacon_text_plain_revokes_session_with_lazy_session_id_lookup() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    transport.enqueue_json("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
    # Initial GET /network/sessions fails transiently; revoke must look it up lazily.
    transport.enqueue("GET", f"{API_BASE}/network/sessions", TransportError("transient"))
    transport.enqueue_json(
        "GET",
        f"{API_BASE}/network/sessions",
        {"sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}]},
    )
    transport.set_json_handler("GET", f"{API_BASE}/network/proxies", {"clients": []})
    transport.set_json_handler(
        "POST",
        f"{API_BASE}/network/revoke-session",
        {"status": "already_revoked"},
        status_code=202,
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200

        # Simulate navigator.sendBeacon("/api/sessions/revoke", "") with text/plain.
        beacon = await client.post(
            "/api/sessions/revoke",
            content=b"",
            headers={"Content-Type": "text/plain;charset=UTF-8"},
        )
        assert beacon.status_code == 200
        assert beacon.json() == {"revoked": True}
        assert app.state.sessions.active_count() == 0

    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID


@pytest.mark.asyncio
async def test_idle_timeout_reaper_revokes_session_after_15_minutes_via_clock_seam() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=10_000.0)
    _stub_valid_connect(transport, clients=[])

    settings = Settings(
        session_idle_timeout_seconds=900,
        session_reaper_interval_seconds=60.0,
    )
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
            assert connect.status_code == 200
            assert app.state.sessions.active_count() == 1

            # Advance 600s (< 900s): session stays alive and activity refreshes last_active_at.
            await clock.advance(600.0)
            mid = await client.get("/api/sessions/current")
            assert mid.status_code == 200
            assert mid.json()["connected"] is True
            assert transport.requests_for("POST", f"{API_BASE}/network/revoke-session") == []

            # Advance another 600s (total 1200s since creation, but only 600s idle): still alive.
            await clock.advance(600.0)
            assert app.state.sessions.active_count() == 1
            assert transport.requests_for("POST", f"{API_BASE}/network/revoke-session") == []

            # Advance another 360s (960s idle > 900s): background reaper wakes & revokes upstream!
            await clock.advance(360.0)
            assert app.state.sessions.active_count() == 0
            revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
            assert len(revoke_reqs) == 1
            assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID

            # Subsequent check reports disconnected without another upstream proxy query.
            after = await client.get("/api/sessions/current")
            assert after.status_code == 200
            assert after.json()["connected"] is False


@pytest.mark.asyncio
async def test_upstream_session_expired_on_refresh_evicts_ram_session() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(transport, clients=[])

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200

        transport.set_handler(
            "GET",
            f"{API_BASE}/network/proxies",
            lambda _req: HttpResponse(status_code=401, text='{"error": {"message": "expired"}}'),
        )
        refresh = await client.get("/api/sessions/current")
        assert refresh.status_code == 200
        assert refresh.json()["connected"] is False
        assert app.state.sessions.active_count() == 0


@pytest.mark.asyncio
async def test_fastapi_serves_compiled_frontend_assets_and_api_404(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<!doctype html><html><body>URnetwork App</body></html>")
    (assets_dir / "bundle.js").write_text("console.log('ok');")

    transport = FakeOutboundTransport()
    clock = FakeClock()
    app = create_app(
        transport=transport,
        clock=clock,
        settings=Settings(frontend_dist_dir=dist_dir),
    )

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        root = await client.get("/")
        assert root.status_code == 200
        assert "URnetwork App" in root.text

        asset = await client.get("/assets/bundle.js")
        assert asset.status_code == 200
        assert "console.log('ok');" in asset.text

        spa_route = await client.get("/some-client-path")
        assert spa_route.status_code == 200
        assert "URnetwork App" in spa_route.text

        missing_api = await client.get("/api/does-not-exist")
        assert missing_api.status_code == 404
        assert "URnetwork App" not in missing_api.text


@pytest.mark.asyncio
async def test_on_demand_idle_expiry_revokes_without_reaper_loop() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=500.0)
    _stub_valid_connect(transport, clients=[])

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200
        assert app.state.sessions.active_count() == 1

        # Advance virtual clock past 15-minute threshold without background reaper running.
        await clock.advance(901.0)
        resp = await client.get("/api/sessions/current")
        assert resp.status_code == 200
        assert resp.json()["connected"] is False
        assert app.state.sessions.active_count() == 0

    revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
    assert len(revoke_reqs) == 1
    assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID


@pytest.mark.asyncio
async def test_revoke_erases_ram_session_even_when_upstream_revoke_fails() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(transport, clients=[])
    transport.set_handler(
        "POST",
        f"{API_BASE}/network/revoke-session",
        lambda _req: TransportError("upstream unreachable"),
    )

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200
        assert app.state.sessions.active_count() == 1

        revoke = await client.post("/api/sessions/revoke")
        assert revoke.status_code == 200
        assert revoke.json() == {"revoked": True}
        assert app.state.sessions.active_count() == 0


@pytest.mark.asyncio
async def test_session_records_never_expose_by_jwt_in_repr() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
    _stub_valid_connect(transport, clients=[])

    app = create_app(transport=transport, clock=clock, settings=Settings())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200

    session_key = connect.cookies["urnetwork_session"]
    record = await app.state.sessions.get_active(session_key, touch=False)
    assert record is not None
    assert FAKE_JWT not in repr(record)


@pytest.mark.asyncio
async def test_unload_beacon_reason_unload_survives_page_refresh_within_grace_window() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=2_000.0)
    _stub_valid_connect(transport, clients=[_make_proxy_entry("cid-1")])

    settings = Settings(unload_revoke_grace_seconds=2.0)
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200

        # Browser fires pagehide beacon on reload.
        beacon = await client.post(
            "/api/sessions/revoke?reason=unload",
            content=b"",
            headers={"Content-Type": "text/plain;charset=UTF-8"},
        )
        assert beacon.status_code == 200
        assert "max-age=0" not in beacon.headers.get("set-cookie", "").lower()

        # Reloaded page calls GET /api/sessions/current 0.5s later -> cancels pending revoke.
        await clock.advance(0.5)
        refresh = await client.get("/api/sessions/current")
        assert refresh.status_code == 200
        assert refresh.json()["connected"] is True
        assert refresh.json()["proxy_count"] == 1

        # Advancing past the original 2s grace window must NOT revoke the resumed session.
        await clock.advance(5.0)
        assert app.state.sessions.active_count() == 1
        assert transport.requests_for("POST", f"{API_BASE}/network/revoke-session") == []


@pytest.mark.asyncio
async def test_unload_beacon_reason_unload_revokes_after_grace_when_tab_closes() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=2_000.0)
    _stub_valid_connect(transport, clients=[])

    settings = Settings(unload_revoke_grace_seconds=2.0)
    app = create_app(transport=transport, clock=clock, settings=settings)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        connect = await client.post("/api/sessions", json={"auth_code": FAKE_AUTH_CODE})
        assert connect.status_code == 200

        beacon = await client.post(
            "/api/sessions/revoke?reason=unload",
            content=b"",
            headers={"Content-Type": "text/plain;charset=UTF-8"},
        )
        assert beacon.status_code == 200
        assert app.state.sessions.active_count() == 1

        # Tab stays closed: after grace window elapses, session is revoked upstream.
        await clock.advance(2.1)
        assert app.state.sessions.active_count() == 0
        revoke_reqs = transport.requests_for("POST", f"{API_BASE}/network/revoke-session")
        assert len(revoke_reqs) == 1
        assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID


