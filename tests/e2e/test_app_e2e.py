"""Full-stack Playwright browser E2E suite against the real FastAPI app & built React UI.

Wires ONLY the two confirmed test seams (`FakeOutboundTransport` + `FakeClock`) into a live
localhost `uvicorn` server serving `frontend/dist`. Zero `page.route` or frontend API mocks.
"""

from __future__ import annotations

import asyncio
import os
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from playwright.sync_api import Browser, Playwright, expect, sync_playwright

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport, RecordedRequest
from urnetwork_reroll.config import Settings, default_frontend_dist_dir
from urnetwork_reroll.core.boundaries import HttpResponse
from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL
from urnetwork_reroll.web.app import create_app

pytestmark = pytest.mark.e2e

API_BASE = "https://api.bringyour.com"
FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.e2e-never-expose-jwt.sig"
FAKE_UPSTREAM_SESSION_ID = "e2e00001-2222-4333-8444-555555555555"
US_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e747c"
JP_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e0081"


class E2EClock(FakeClock):
    """FakeClock variant for browser E2E: instant short warmups, controllable 65s cooldowns."""

    def __init__(self, start: float = 1_000.0) -> None:
        super().__init__(start=start)
        self.rate_limit_waiting = threading.Event()

    async def sleep(
        self,
        seconds: float,
        *,
        cancel_event: asyncio.Event | None = None,
    ) -> bool:
        if cancel_event is not None and cancel_event.is_set():
            self.sleep_calls.append(seconds)
            return False

        # Complete short warmup delays immediately so Rolls stream promptly in browser tests.
        if seconds <= 10.0:
            self.sleep_calls.append(seconds)
            self._now += seconds
            await asyncio.sleep(0)
            return True

        # Signal when a 65s URnetwork rate-limit cooldown enters sleep so the test can
        # deterministically assert the live countdown banner before advancing virtual time.
        if seconds >= 60.0:
            self.rate_limit_waiting.set()

        return await super().sleep(seconds, cancel_event=cancel_event)


class LiveTestServer:
    """In-process real uvicorn server running FastAPI + built SPA over shared test seams."""

    def __init__(self, *, settings: Settings | None = None) -> None:
        self.transport = FakeOutboundTransport()
        self.clock = E2EClock()
        dist_dir = default_frontend_dist_dir()
        if not (dist_dir / "index.html").is_file():
            raise RuntimeError(
                f"Compiled frontend bundle not found at {dist_dir}. "
                "Run `cd frontend && npm ci && npm run build` before Playwright E2E tests."
            )

        resolved_settings = settings or Settings(
            frontend_dist_dir=dist_dir,
            max_rolls_default=15,
            max_rolls_hard_limit=30,
            session_idle_timeout_seconds=900,
        )
        self.app = create_app(
            transport=self.transport,
            clock=self.clock,
            settings=resolved_settings,
        )

        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(64)
        self.port = self._sock.getsockname()[1]
        self.base_url = f"http://127.0.0.1:{self.port}"

        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._startup_error: BaseException | None = None

    def start(self) -> None:
        config = uvicorn.Config(
            self.app,
            host="127.0.0.1",
            port=self.port,
            log_level="warning",
            lifespan="on",
        )
        self._server = uvicorn.Server(config)
        self._server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._ready.set()
            try:
                assert self._server is not None
                loop.run_until_complete(self._server.serve(sockets=[self._sock]))
            except BaseException as exc:  # pragma: no cover - surfaced on join
                self._startup_error = exc
            finally:
                loop.close()

        self._thread = threading.Thread(target=_run, name="e2e-uvicorn", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5.0)

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            if self._startup_error is not None:
                raise RuntimeError("Live test server crashed on startup") from self._startup_error
            try:
                resp = httpx.get(f"{self.base_url}/api/health", timeout=1.0)
                if resp.status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.05)
        raise TimeoutError(f"Live test server did not become healthy at {self.base_url}")

    def advance_clock(self, seconds: float) -> None:
        assert self._loop is not None
        future = asyncio.run_coroutine_threadsafe(self.clock.advance(seconds), self._loop)
        future.result(timeout=5.0)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        try:
            self._sock.close()
        except OSError:
            pass


@contextmanager
def run_live_server(*, settings: Settings | None = None) -> Iterator[LiveTestServer]:
    server = LiveTestServer(settings=settings)
    server.start()
    try:
        yield server
    finally:
        server.stop()


def _resolve_chromium_executable(playwright: Playwright) -> str | None:
    default_path = Path(playwright.chromium.executable_path)
    if default_path.is_file():
        return None

    # Reuse a pre-cached Chromium revision when present (e.g., container / CI browser cache).
    cache_roots: list[Path] = []
    env_browsers_path = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if env_browsers_path:
        cache_roots.append(Path(env_browsers_path))
    cache_roots.append(Path.home() / ".cache" / "ms-playwright")

    candidates: list[Path] = []
    for root in cache_roots:
        if root.is_dir():
            candidates.extend(sorted(root.glob("chromium-*/chrome-linux64/chrome"), reverse=True))
            candidates.extend(sorted(root.glob("chromium-*/chrome-linux/chrome"), reverse=True))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        executable_path = _resolve_chromium_executable(p)
        launch_kwargs: dict[str, Any] = {"headless": True}
        if executable_path is not None:
            launch_kwargs["executable_path"] = executable_path
        chromium = p.chromium.launch(**launch_kwargs)
        try:
            yield chromium
        finally:
            chromium.close()


def _maybe_capture_screenshot(page: Any, filename: str) -> None:
    target_dir = os.environ.get("E2E_SCREENSHOT_DIR", "").strip()
    if not target_dir:
        return
    output_dir = Path(target_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    page.screenshot(
        path=str(output_dir / filename),
        full_page=True,
        animations="disabled",
    )


def _make_proxy_entry(
    client_id: str,
    *,
    description: str = "HTTPS proxy · United States",
    auth_token: str = "tokE2e1",
    proxy_host: str = "us.proxy.ur.io",
    https_port: int = 443,
    http_port: int = 7172,
) -> dict[str, Any]:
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
                    "provider_count": 64,
                    "stable": True,
                },
                {
                    "location_id": JP_LOCATION_ID,
                    "location_type": "country",
                    "name": "Japan",
                    "country_code": "jp",
                    "provider_count": 18,
                    "stable": True,
                },
            ]
        },
    )


def _stub_exit_profile(
    transport: FakeOutboundTransport,
    *,
    proxy_url: str,
    ip: str,
    ippure_payload: dict[str, Any],
    proxycheck_payload: dict[str, Any] | None = None,
    scamalytics_html: str | None = None,
    rdap_port43: str | None = None,
) -> None:
    """Register direct & proxied screening responses keyed by proxy_url / IP."""

    def _make_echo_handler(prev: Any) -> Any:
        def _handler(req: RecordedRequest) -> HttpResponse:
            if req.proxy_url == proxy_url:
                return HttpResponse(status_code=200, text=f"{ip}\n")
            if prev is not None:
                return prev(req)
            raise AssertionError(f"Unexpected echo request for proxy {req.proxy_url!r}")

        return _handler

    for echo_url in ECHO_URLS:
        prev = transport._handlers.get(("GET", echo_url))
        transport.set_handler("GET", echo_url, _make_echo_handler(prev))

    prev_ippure = transport._handlers.get(("GET", IPPURE_URL))

    def _ippure_handler(req: RecordedRequest) -> HttpResponse:
        if req.proxy_url == proxy_url:
            import json

            return HttpResponse(
                status_code=200,
                text=json.dumps(ippure_payload),
                headers={"content-type": "application/json"},
            )
        if prev_ippure is not None:
            return prev_ippure(req)
        raise AssertionError(f"Unexpected IPPure request for proxy {req.proxy_url!r}")

    transport.set_handler("GET", IPPURE_URL, _ippure_handler)

    if proxycheck_payload is not None:
        transport.set_json_handler(
            "GET",
            f"https://proxycheck.io/v2/{ip}?vpn=1&asn=1&risk=1",
            proxycheck_payload,
        )
    if scamalytics_html is not None:
        transport.set_handler(
            "GET",
            f"https://scamalytics.com/ip/{ip}",
            lambda _req, html=scamalytics_html: HttpResponse(status_code=200, text=html),
        )
    if rdap_port43 is not None:
        transport.set_json_handler(
            "GET",
            f"https://rdap.arin.net/registry/ip/{ip}",
            {"port43": rdap_port43},
        )


def test_bilingual_toggle_glossary_labels_and_footer_disclaimers(browser: Browser) -> None:
    """Switching zh/en updates glossary-compliant labels (`授权码`) and footer disclaimers."""
    with run_live_server() as server:
        _stub_provider_locations(server.transport)

        context = browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        try:
            page.goto(server.base_url, wait_until="networkidle")

            # English default
            expect(
                page.get_by_role("heading", name="URnetwork Residential Proxy Reroller")
            ).to_be_visible()
            expect(page.get_by_label("Auth Code", exact=True)).to_be_visible()
            expect(page.locator("footer")).to_contain_text("Unofficial community tool")
            expect(page.locator("footer")).to_contain_text("Zero persistence")
            expect(page.locator("footer")).to_contain_text("Terms of Service")

            # Switch to Chinese (`zh`)
            page.get_by_role("radio", name="中文").click()
            expect(page.get_by_role("heading", name="URnetwork 家宽代理抽卡工具")).to_be_visible()
            expect(page.get_by_label("授权码", exact=True)).to_be_visible()
            expect(page.locator("footer")).to_contain_text("非官方社区工具")
            expect(page.locator("footer")).to_contain_text("零持久化保障")
            expect(page.locator("footer")).to_contain_text("服务条款")

            _maybe_capture_screenshot(page, "e2e-main-zh.png")

            # Locale choice persists across reload via localStorage
            page.reload(wait_until="networkidle")
            expect(page.get_by_label("授权码", exact=True)).to_be_visible()

            # Dark mode toggle: Dark -> persists across reload -> Light -> System
            theme_toggle = page.get_by_test_id("theme-toggle")
            expect(theme_toggle).to_be_visible()
            page.get_by_test_id("theme-option-dark").click()
            expect(page.locator("html")).to_have_class("dark")
            assert page.evaluate("() => document.documentElement.style.colorScheme") == "dark"

            page.reload(wait_until="networkidle")
            expect(page.locator("html")).to_have_class("dark")
            assert page.evaluate("() => document.documentElement.style.colorScheme") == "dark"
            _maybe_capture_screenshot(page, "e2e-main-dark-zh.png")

            page.get_by_test_id("theme-option-light").click()
            expect(page.locator("html")).not_to_have_class("dark")
            assert page.evaluate("() => document.documentElement.style.colorScheme") == "light"

            page.get_by_test_id("theme-option-system").click()
            assert (
                page.evaluate("() => window.localStorage.getItem('urnetwork_reroll_theme')")
                == "system"
            )

            # Switch back to English (`en`)
            page.get_by_role("radio", name="English").click()
            expect(page.get_by_label("Auth Code", exact=True)).to_be_visible()

            assert errors == []
        finally:
            context.close()


def test_proxy_overview_states_and_non_destructive_check_diagnostics(browser: Browser) -> None:
    """Covers 0-Proxy ready, >1 Pro multi-Proxy refusal, and 1-Proxy non-destructive Check."""
    with run_live_server() as server:
        t = server.transport
        _stub_provider_locations(t)
        t.set_json_handler("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
        t.set_json_handler(
            "GET",
            f"{API_BASE}/network/sessions",
            {
                "current_session_id": FAKE_UPSTREAM_SESSION_ID,
                "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
            },
        )
        t.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

        current_proxies: list[dict[str, Any]] = []
        t.set_handler(
            "GET",
            f"{API_BASE}/network/proxies",
            lambda _req: HttpResponse(
                status_code=200,
                text=__import__("json").dumps({"clients": current_proxies}),
                headers={"content-type": "application/json"},
            ),
        )

        # Prepare 1-Proxy non-Residential datacenter Exit for diagnostic inspection
        existing_proxy = _make_proxy_entry(
            "client-inspect-1",
            description="HTTPS proxy · United States",
            auth_token="tokInspect1",
        )
        existing_url = existing_proxy["proxy_client"]["https_proxy_url"]
        _stub_exit_profile(
            t,
            proxy_url=existing_url,
            ip="203.0.113.44",
            ippure_payload={
                "ip": "203.0.113.44",
                "isResidential": False,
                "isBroadcast": False,
                "fraudScore": 72,
                "countryCode": "US",
                "asOrganization": "RAVNIX LLC",
            },
            proxycheck_payload={
                "status": "ok",
                "203.0.113.44": {
                    "provider": "RAVNIX LLC",
                    "asn": "AS399629",
                    "city": "Ashburn",
                    "region": "Virginia",
                    "isocode": "US",
                    "proxy": "no",
                    "type": "Hosting",
                    "risk": 66,
                    "devices": {"address": 4, "subnet": 12},
                },
            },
            scamalytics_html=(
                '<pre>{"score": "48", "risk": "medium", "is_blacklisted_external": false}</pre>'
            ),
            rdap_port43="whois.ripe.net",
        )

        context = browser.new_context(locale="en-US", viewport={"width": 1280, "height": 900})
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        try:
            page.goto(server.base_url, wait_until="networkidle")

            # 1) 0-Proxy state
            current_proxies[:] = []
            page.get_by_label("Auth Code", exact=True).fill("UR-E2E-ZERO-001")
            page.get_by_role("button", name="Connect Session").click()
            expect(page.get_by_text("Session Active")).to_be_visible()
            expect(page.get_by_text("No active Proxy found — ready")).to_be_visible()
            expect(page.get_by_test_id("start-hunt-button")).to_be_enabled()

            page.get_by_role("button", name="Disconnect & Revoke Session").click()
            expect(
                page.get_by_text("Session revoked upstream and cleared from memory.")
            ).to_be_visible()

            # 2) >1 Pro multi-Proxy refusal
            current_proxies[:] = [
                _make_proxy_entry("client-pro-1", description="Pro Proxy A", auth_token="tokProA"),
                _make_proxy_entry("client-pro-2", description="Pro Proxy B", auth_token="tokProB"),
            ]
            page.get_by_label("Auth Code", exact=True).fill("UR-E2E-PRO-002")
            page.get_by_role("button", name="Connect Session").click()
            expect(
                page.get_by_text("Multiple Proxies detected (Pro plan unsupported)")
            ).to_be_visible()
            expect(page.get_by_text("Pro Proxy A")).to_be_visible()
            expect(page.get_by_text("Pro Proxy B")).to_be_visible()
            expect(page.get_by_test_id("start-hunt-button")).to_be_disabled()

            page.get_by_role("button", name="Disconnect & Revoke Session").click()
            expect(page.get_by_label("Auth Code", exact=True)).to_be_visible()

            # 3) 1-Proxy state + Check Current Proxy with all 5 diagnostic badges
            current_proxies[:] = [existing_proxy]
            page.get_by_label("Auth Code", exact=True).fill("UR-E2E-SINGLE-003")
            page.get_by_role("button", name="Connect Session").click()
            expect(page.get_by_text("Active Proxy")).to_be_visible()
            expect(page.get_by_text(existing_url)).to_be_visible()

            page.get_by_role("button", name="Check Current Proxy").click()
            badges = page.get_by_test_id("diagnostic-badges")
            expect(badges).to_be_visible()
            expect(badges).to_contain_text("Non-Residential")
            expect(badges).to_contain_text("203.0.113.44")
            expect(badges).to_contain_text("Single-Exit Lock")
            expect(badges).to_contain_text("5/5 probes")
            expect(badges).to_contain_text("IPPure")
            expect(badges).to_contain_text("fraudScore: 72")
            expect(badges).to_contain_text("proxycheck.io")
            expect(badges).to_contain_text("Hosting")
            expect(badges).to_contain_text("devices: 4 / 12")
            expect(badges).to_contain_text("Scamalytics")
            expect(badges).to_contain_text("score: 48 (medium)")
            expect(badges).to_contain_text("RDAP")
            expect(badges).to_contain_text("RIR: whois.ripe.net")

            # Non-destructive guarantee: zero remove-client or auth-client requests
            assert t.requests_for("POST", f"{API_BASE}/network/remove-client") == []
            assert t.requests_for("POST", f"{API_BASE}/network/auth-client") == []

            # Disconnect & confirm upstream revocation
            page.get_by_role("button", name="Disconnect & Revoke Session").click()
            expect(page.get_by_label("Auth Code", exact=True)).to_be_visible()
            assert len(t.requests_for("POST", f"{API_BASE}/network/revoke-session")) >= 3
            assert FAKE_JWT not in page.content()
            assert errors == []
        finally:
            context.close()


def test_full_hunt_replace_confirmation_rate_limit_result_card_and_revoke(
    browser: Browser,
) -> None:
    """1-Proxy confirm modal -> live SSE Hunt + 65s countdown -> Result Card -> Revoke."""
    with run_live_server() as server:
        t = server.transport
        _stub_provider_locations(t)
        t.set_json_handler("POST", f"{API_BASE}/auth/code-login", {"by_jwt": FAKE_JWT})
        t.set_json_handler(
            "GET",
            f"{API_BASE}/network/sessions",
            {
                "current_session_id": FAKE_UPSTREAM_SESSION_ID,
                "sessions": [{"session_id": FAKE_UPSTREAM_SESSION_ID, "current": True}],
            },
        )
        t.set_json_handler("POST", f"{API_BASE}/network/revoke-session", {"status": "revoked"})

        initial_proxy = _make_proxy_entry(
            "client-existing-1",
            description="HTTPS proxy · United States",
            auth_token="tokInit1",
        )
        roll1_proxy = _make_proxy_entry(
            "client-roll-1",
            description="HTTPS proxy · United States",
            auth_token="tokRoll1",
        )
        roll2_proxy = _make_proxy_entry(
            "client-roll-2",
            description="HTTPS proxy · United States",
            auth_token="tokRoll2",
        )

        active_proxies: list[dict[str, Any]] = [initial_proxy]
        create_attempts = {"count": 0}

        def _list_proxies(_req: RecordedRequest) -> HttpResponse:
            import json

            return HttpResponse(
                status_code=200,
                text=json.dumps({"clients": list(active_proxies)}),
                headers={"content-type": "application/json"},
            )

        def _remove_client(req: RecordedRequest) -> HttpResponse:
            target_id = (req.json_body or {}).get("client_id")
            active_proxies[:] = [p for p in active_proxies if p["client_id"] != target_id]
            return HttpResponse(
                status_code=200,
                text="{}",
                headers={"content-type": "application/json"},
            )

        def _create_client(_req: RecordedRequest) -> HttpResponse:
            import json

            create_attempts["count"] += 1
            n = create_attempts["count"]
            if n == 1:
                active_proxies[:] = [roll1_proxy]
                return HttpResponse(
                    status_code=200,
                    text=json.dumps({"client_id": roll1_proxy["client_id"]}),
                    headers={"content-type": "application/json"},
                )
            if n == 2:
                # Trigger URnetwork 5-creates-per-minute rate limit on Roll #2 first attempt
                return HttpResponse(
                    status_code=200,
                    text=json.dumps({"error": {"message": "too many requests in a minute"}}),
                    headers={"content-type": "application/json"},
                )
            active_proxies[:] = [roll2_proxy]
            return HttpResponse(
                status_code=200,
                text=json.dumps({"client_id": roll2_proxy["client_id"]}),
                headers={"content-type": "application/json"},
            )

        t.set_handler("GET", f"{API_BASE}/network/proxies", _list_proxies)
        t.set_handler("POST", f"{API_BASE}/network/remove-client", _remove_client)
        t.set_handler("POST", f"{API_BASE}/network/auth-client", _create_client)

        # Roll #1: Single-Exit passes, IPPure rejects as non-Residential (short-circuits proxycheck)
        _stub_exit_profile(
            t,
            proxy_url=roll1_proxy["proxy_client"]["https_proxy_url"],
            ip="198.51.100.11",
            ippure_payload={
                "ip": "198.51.100.11",
                "isResidential": False,
                "isBroadcast": False,
                "fraudScore": 61,
                "countryCode": "US",
                "asOrganization": "Cloud Datacenter Inc.",
            },
        )

        # Roll #2: Full clean Residential pass
        winning_https_url = roll2_proxy["proxy_client"]["https_proxy_url"]
        winning_http_basic = "http://tokRoll2:@us.proxy.ur.io:7172"
        _stub_exit_profile(
            t,
            proxy_url=winning_https_url,
            ip="73.42.18.9",
            ippure_payload={
                "ip": "73.42.18.9",
                "isResidential": True,
                "isBroadcast": False,
                "fraudScore": 4,
                "countryCode": "US",
                "asOrganization": "Comcast Cable Communications",
            },
            proxycheck_payload={
                "status": "ok",
                "73.42.18.9": {
                    "provider": "Comcast Cable Communications",
                    "asn": "AS7922",
                    "city": "Seattle",
                    "region": "Washington",
                    "isocode": "US",
                    "proxy": "no",
                    "type": "Residential",
                    "risk": 0,
                    "devices": {"address": 1, "subnet": 5},
                },
            },
            scamalytics_html=(
                '<pre>{"score": "3", "risk": "low", "is_blacklisted_external": false}</pre>'
            ),
            rdap_port43="whois.arin.net",
        )

        context = browser.new_context(
            locale="en-US",
            viewport={"width": 1280, "height": 900},
            permissions=["clipboard-read", "clipboard-write"],
        )
        page = context.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))

        try:
            page.goto(server.base_url, wait_until="networkidle")

            # Connect with Auth Code (1 existing Proxy)
            page.get_by_label("Auth Code", exact=True).fill("UR-E2E-HUNT-004")
            page.get_by_role("button", name="Connect Session").click()
            expect(page.get_by_text("Active Proxy")).to_be_visible()

            # Clicking Start Hunt opens the 1-Proxy replace confirmation modal
            page.get_by_test_id("start-hunt-button").click()
            expect(page.get_by_role("alertdialog")).to_be_visible()
            expect(page.get_by_text("Replace existing Proxy?")).to_be_visible()

            # Confirm replacement to launch live SSE Hunt
            page.get_by_test_id("confirm-replace-action").click()

            # Roll #2 triggers URnetwork 5/min rate-limit countdown banner after Roll #1 fails.
            # Main progress card shows ONLY the current Roll (#2) + live detection progress;
            # Roll #1 is moved out of the main card into the History secondary dialog!
            timeline = page.get_by_test_id("roll-timeline")
            rate_banner = page.get_by_test_id("rate-limit-banner")
            expect(rate_banner).to_be_visible()
            expect(rate_banner).to_contain_text("Roll #2 paused")
            assert server.clock.rate_limit_waiting.wait(timeout=5.0)

            expect(timeline.get_by_test_id("current-roll-card")).to_be_visible()
            expect(timeline.get_by_test_id("roll-card-2")).to_be_visible()
            expect(timeline.get_by_test_id("roll-card-1")).to_have_count(0)
            detection_progress = timeline.get_by_test_id("detection-progress")
            expect(detection_progress).to_be_visible()
            expect(detection_progress).to_contain_text("Create Proxy")
            expect(detection_progress).to_contain_text("Single-Exit Lock")

            # History secondary menu button shows (1) and opens Roll #1 details on demand
            history_btn = page.get_by_test_id("roll-history-trigger")
            expect(history_btn).to_be_enabled()
            expect(history_btn).to_contain_text("History (1)")
            history_btn.click()

            history_dialog = page.get_by_test_id("roll-history-dialog")
            expect(history_dialog).to_be_visible()
            roll1_card = history_dialog.get_by_test_id("roll-card-1")
            expect(roll1_card).to_be_visible()
            expect(roll1_card).to_contain_text("Rejected")
            expect(roll1_card).to_contain_text("198.51.100.11")
            roll1_card.get_by_role("button", name="Exit diagnostics").click()
            expect(roll1_card).to_contain_text("Skipped")
            expect(roll1_card).not_to_contain_text("Unavailable")
            _maybe_capture_screenshot(page, "e2e-history-dialog-light.png")

            # Close history dialog before advancing clock
            page.keyboard.press("Escape")
            expect(history_dialog).to_be_hidden()

            # Advance virtual Clock by 65s so Roll #2 resumes deterministically
            server.advance_clock(65.0)

            # Winning Result Card renders with Residential verdict & all diagnostic badges
            result_card = page.get_by_test_id("result-card")
            expect(result_card).to_be_visible()
            expect(result_card).to_contain_text("Residential Exit Found")
            expect(result_card).to_contain_text("Matched on Roll #2")
            expect(page.get_by_test_id("result-https-proxy-url")).to_have_text(winning_https_url)
            expect(result_card).to_contain_text("Single-Exit Lock")
            expect(result_card).to_contain_text("IPPure")
            expect(result_card).to_contain_text("fraudScore: 4")
            expect(result_card).to_contain_text("proxycheck.io")
            expect(result_card).to_contain_text("devices: 1 / 5")
            expect(result_card).to_contain_text("Scamalytics")
            expect(result_card).to_contain_text("score: 3 (low)")
            expect(result_card).to_contain_text("RDAP")
            expect(result_card).to_contain_text("RIR: whois.arin.net")

            # Current Roll #2 detection progress shows completed steps; Roll #1 stays in History
            expect(timeline.get_by_test_id("roll-card-2")).to_be_visible()
            expect(timeline.get_by_test_id("roll-card-1")).to_have_count(0)
            expect(timeline.get_by_test_id("detection-step-single_exit")).to_have_attribute(
                "data-status", "pass"
            )
            expect(timeline.get_by_test_id("detection-step-ippure")).to_have_attribute(
                "data-status", "pass"
            )
            expect(timeline.get_by_test_id("detection-step-proxycheck")).to_have_attribute(
                "data-status", "pass"
            )
            expect(timeline.get_by_test_id("detection-step-diagnostics")).to_have_attribute(
                "data-status", "done"
            )

            # Copy HTTPS Proxy URL updates button state & writes to clipboard
            copy_btn = page.get_by_test_id("copy-https-proxy-button")
            copy_btn.click()
            expect(copy_btn).to_contain_text("Copied")
            assert page.evaluate("() => navigator.clipboard.readText()") == winning_https_url

            # Expand collapsible legacy HTTP Basic URL & curl command
            expect(result_card).not_to_contain_text(winning_http_basic)
            page.get_by_test_id("result-legacy-toggle").click()
            expect(result_card).to_contain_text(winning_http_basic)
            expect(result_card).to_contain_text("curl -x")

            _maybe_capture_screenshot(page, "e2e-result-card-en.png")

            # Capture dark mode screenshot on full Result Card + Live Hunt Progress
            page.get_by_test_id("theme-option-dark").click()
            expect(page.locator("html")).to_have_class("dark")
            _maybe_capture_screenshot(page, "e2e-result-card-dark-en.png")
            page.get_by_test_id("theme-option-light").click()
            expect(page.locator("html")).not_to_have_class("dark")

            # Re-check Current Proxy directly from Result Card (non-destructive, still passing)
            result_card.get_by_role("button", name="Re-check Current Proxy").click()
            expect(result_card).to_contain_text("73.42.18.9")
            expect(page.get_by_test_id("result-card-title")).to_have_text("Residential Exit Found")
            expect(page.get_by_test_id("result-card-status-badge")).to_have_text("Residential")

            # Simulate Exit Drift on the winning Proxy and Re-check: header & badge must update!
            for idx, echo_url in enumerate(ECHO_URLS):
                drift_ip = "73.42.18.9" if idx % 2 == 0 else "198.51.100.99"
                t.set_handler(
                    "GET",
                    echo_url,
                    lambda _req, ip=drift_ip: HttpResponse(status_code=200, text=f"{ip}\n"),
                )
            result_card.get_by_role("button", name="Re-check Current Proxy").click()
            expect(page.get_by_test_id("result-card-title")).to_have_text("Exit Drift Detected")
            expect(page.get_by_test_id("result-card-status-badge")).to_have_text("Exit Drift")
            expect(result_card).not_to_contain_text("Residential Exit Found")

            # Verify Chinese translations for Exit Drift ResultCard header & Skipped Roll stages
            page.get_by_role("radio", name="中文").click()
            page.get_by_test_id("theme-option-dark").click()
            expect(page.locator("html")).to_have_class("dark")
            expect(page.get_by_test_id("result-card-title")).to_have_text("检测到出口漂移")
            expect(page.get_by_test_id("result-card-status-badge")).to_have_text("出口漂移")
            page.get_by_test_id("roll-history-trigger").click()
            history_dialog_zh = page.get_by_test_id("roll-history-dialog")
            expect(history_dialog_zh).to_be_visible()
            roll1_zh = history_dialog_zh.get_by_test_id("roll-card-1")
            roll1_zh.get_by_role("button", name="出口诊断详情").click()
            expect(roll1_zh).to_contain_text("已跳过")
            expect(roll1_zh).not_to_contain_text("不可用")
            _maybe_capture_screenshot(page, "e2e-history-dialog-dark-zh.png")
            page.keyboard.press("Escape")
            expect(history_dialog_zh).to_be_hidden()
            page.get_by_test_id("theme-option-light").click()
            page.get_by_role("radio", name="English").click()

            # Disconnect & Revoke Session from Session Status Bar
            page.get_by_test_id("session-status-bar").get_by_role(
                "button", name="Disconnect & Revoke Session"
            ).click()
            expect(
                page.get_by_text("Session revoked upstream and cleared from memory.")
            ).to_be_visible()
            expect(page.get_by_label("Auth Code", exact=True)).to_be_visible()

            revoke_reqs = t.requests_for("POST", f"{API_BASE}/network/revoke-session")
            assert len(revoke_reqs) == 1
            assert revoke_reqs[0].json_body["session_id"] == FAKE_UPSTREAM_SESSION_ID
            assert revoke_reqs[0].json_body["operation_id"]

            # Verify IPPure short-circuiting on Roll #1 (no proxycheck lookup for 198.51.100.11)
            assert not any(
                "198.51.100.11" in r.url and "proxycheck.io" in r.url for r in t.requests
            )

            # Zero credential leakage into DOM or storage
            assert FAKE_JWT not in page.content()
            assert errors == []
        finally:
            context.close()
