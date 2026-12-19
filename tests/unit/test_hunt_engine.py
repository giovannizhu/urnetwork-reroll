"""Unit tests for LocationStrategy, ProviderLocationCatalog, and HuntEngine core behaviors."""

from __future__ import annotations

import pytest

from tests.fakes.clock import FakeClock
from tests.fakes.transport import FakeOutboundTransport
from urnetwork_reroll.core.locations import (
    LocationStrategy,
    ProviderLocationCatalog,
    UniformCountryLocationStrategy,
)
from urnetwork_reroll.core.urnetwork import URnetworkClient

API_BASE = "https://api.bringyour.com"
US_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e747c"
DE_LOCATION_ID = "018bab1d-60e8-27a7-3757-6b11fd7e0002"
NYC_CITY_ID = "018bab1d-60e8-27a7-3757-6b11fd7e9999"


@pytest.mark.asyncio
async def test_provider_location_catalog_filters_normalizes_and_caches_with_ttl() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock(start=1_000.0)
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
                },
                {
                    "location_id": NYC_CITY_ID,
                    "location_type": "city",
                    "name": "New York",
                    "country_code": "us",
                    "provider_count": 10,
                    "stable": True,
                },
                {
                    "location_id": DE_LOCATION_ID,
                    "location_type": "country",
                    "name": "Germany",
                    "country_code": "de",
                    "provider_count": 19,
                    "stable": False,
                },
            ]
        },
    )

    urnetwork = URnetworkClient(transport=transport, base_url=API_BASE)
    catalog = ProviderLocationCatalog(urnetwork=urnetwork, clock=clock, ttl_seconds=300.0)

    first = await catalog.list_countries()
    assert [c.country_code for c in first] == ["DE", "US"]
    assert first[1].location_id == US_LOCATION_ID
    assert first[1].name == "United States"
    assert first[1].provider_count == 42
    assert first[1].stable is True
    assert first[0].stable is False
    assert len(transport.requests_for("GET", f"{API_BASE}/network/provider-locations")) == 1

    # Within TTL -> served from cache without another upstream call.
    await clock.advance(299.0)
    second = await catalog.list_countries()
    assert second == first
    assert len(transport.requests_for("GET", f"{API_BASE}/network/provider-locations")) == 1

    # Past TTL -> refreshes from upstream.
    await clock.advance(2.0)
    await catalog.list_countries()
    assert len(transport.requests_for("GET", f"{API_BASE}/network/provider-locations")) == 2


@pytest.mark.asyncio
async def test_uniform_country_location_strategy_implements_protocol() -> None:
    transport = FakeOutboundTransport()
    clock = FakeClock()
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
    urnetwork = URnetworkClient(transport=transport, base_url=API_BASE)
    catalog = ProviderLocationCatalog(urnetwork=urnetwork, clock=clock)
    us = await catalog.resolve_country("us")
    assert us is not None

    strategy = UniformCountryLocationStrategy(us)
    assert isinstance(strategy, LocationStrategy)
    t1 = await strategy.next_location(1)
    t2 = await strategy.next_location(2)
    assert t1.location_id == US_LOCATION_ID
    assert t1.country_code == "US"
    assert t1.label == "United States"
    assert t2 == t1


@pytest.mark.asyncio
async def test_custom_location_strategy_can_rotate_locations_per_roll() -> None:
    import asyncio
    import json

    from urnetwork_reroll.core.boundaries import HttpResponse
    from urnetwork_reroll.core.hunt import HuntConfig, HuntEngine
    from urnetwork_reroll.core.locations import LocationTarget
    from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL, ScreeningPipeline

    class RotatingCityStrategy:
        def __init__(self, targets: list[LocationTarget]) -> None:
            self._targets = targets

        async def next_location(self, roll_number: int) -> LocationTarget:
            return self._targets[(roll_number - 1) % len(self._targets)]

    transport = FakeOutboundTransport()
    clock = FakeClock()
    seen_location_ids: list[str] = []

    def _handle_create(req):
        loc_id = req.json_body["proxy_config"]["initial_device_state"]["location"][
            "connect_location_id"
        ]["location_id"]
        seen_location_ids.append(loc_id)
        cid = f"cid-{len(seen_location_ids)}"
        return HttpResponse(status_code=200, text=json.dumps({"client_id": cid}))

    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/remove-client", {})
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps(
                {
                    "clients": [
                        {
                            "client_id": f"cid-{len(seen_location_ids)}",
                            "description": "HTTPS proxy",
                            "proxy_client": {
                                "client_id": f"cid-{len(seen_location_ids)}",
                                "https_proxy_url": f"https://tok{len(seen_location_ids)}.us.proxy.ur.io:443",
                            },
                        }
                    ]
                }
            ),
        ),
    )
    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda _req: HttpResponse(status_code=200, text="1.2.3.4\n"),
        )
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {"ip": "1.2.3.4", "isResidential": False, "isBroadcast": False, "countryCode": "US"},
    )

    urnetwork = URnetworkClient(transport=transport, base_url=API_BASE)
    pipeline = ScreeningPipeline(transport=transport)
    engine = HuntEngine(urnetwork=urnetwork, screening=pipeline, clock=clock)
    strategy = RotatingCityStrategy(
        [
            LocationTarget(location_id="loc-city-a", country_code="US", label="City A"),
            LocationTarget(location_id="loc-city-b", country_code="US", label="City B"),
        ]
    )

    collected = []

    async def _collect():
        async for ev in engine.run(
            by_jwt="jwt",
            location_strategy=strategy,
            config=HuntConfig(country_code="US", country_name="United States", max_rolls=2),
            initial_proxies=[],
        ):
            collected.append(ev)

    task = asyncio.create_task(_collect())
    for _ in range(4):
        await asyncio.sleep(0)
        if task.done():
            break
        await clock.advance(6.0)
    await task

    assert seen_location_ids == ["loc-city-a", "loc-city-b"]
    roll_starts = [e.data["location_label"] for e in collected if e.event == "roll_started"]
    assert roll_starts == ["City A", "City B"]
    assert collected[-1].event == "hunt_exhausted"


@pytest.mark.asyncio
async def test_hunt_engine_emits_live_roll_progress_milestones_and_short_circuits() -> None:
    import asyncio
    import json

    from urnetwork_reroll.core.boundaries import HttpResponse
    from urnetwork_reroll.core.hunt import HuntConfig, HuntEngine
    from urnetwork_reroll.core.locations import LocationOption, UniformCountryLocationStrategy
    from urnetwork_reroll.core.screening import ECHO_URLS, IPPURE_URL, ScreeningPipeline

    transport = FakeOutboundTransport()
    clock = FakeClock()

    created_seq = 0
    roll1_proxy = "https://tok1.us.proxy.ur.io:443"
    roll2_proxy = "https://tok2.us.proxy.ur.io:443"
    dc_ip = "198.51.100.10"
    res_ip = "73.88.14.21"

    def _handle_create(_req):
        nonlocal created_seq
        created_seq += 1
        return HttpResponse(status_code=200, text=json.dumps({"client_id": f"cid-{created_seq}"}))

    transport.set_handler("POST", f"{API_BASE}/network/auth-client", _handle_create)
    transport.set_json_handler("POST", f"{API_BASE}/network/remove-client", {})
    transport.set_handler(
        "GET",
        f"{API_BASE}/network/proxies",
        lambda _req: HttpResponse(
            status_code=200,
            text=json.dumps(
                {
                    "clients": [
                        {
                            "client_id": f"cid-{created_seq}",
                            "description": "HTTPS proxy",
                            "proxy_client": {
                                "client_id": f"cid-{created_seq}",
                                "https_proxy_url": roll1_proxy if created_seq == 1 else roll2_proxy,
                            },
                        }
                    ]
                }
            ),
        ),
    )

    for url in ECHO_URLS:
        transport.set_handler(
            "GET",
            url,
            lambda req: HttpResponse(
                status_code=200,
                text=f"{dc_ip if req.proxy_url == roll1_proxy else res_ip}\n",
            ),
        )

    transport.set_handler(
        "GET",
        IPPURE_URL,
        lambda req: HttpResponse(
            status_code=200,
            text=json.dumps(
                {
                    "ip": dc_ip,
                    "isResidential": False,
                    "isBroadcast": False,
                    "countryCode": "US",
                }
                if req.proxy_url == roll1_proxy
                else {
                    "ip": res_ip,
                    "isResidential": True,
                    "isBroadcast": False,
                    "countryCode": "US",
                }
            ),
        ),
    )
    transport.set_json_handler(
        "GET",
        f"https://proxycheck.io/v2/{res_ip}?vpn=1&asn=1&risk=1",
        {
            "status": "ok",
            res_ip: {
                "provider": "Comcast Cable",
                "asn": "AS7922",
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
        lambda _req: HttpResponse(status_code=200, text='<pre>{"score": "4", "risk": "low"}</pre>'),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{res_ip}",
        {"port43": "whois.arin.net"},
    )

    urnetwork = URnetworkClient(transport=transport, base_url=API_BASE)
    pipeline = ScreeningPipeline(transport=transport)
    engine = HuntEngine(urnetwork=urnetwork, screening=pipeline, clock=clock)
    strategy = UniformCountryLocationStrategy(
        LocationOption(
            location_id=US_LOCATION_ID,
            country_code="US",
            name="United States",
            provider_count=42,
            stable=True,
        )
    )

    collected = []

    async def _collect():
        async for ev in engine.run(
            by_jwt="jwt",
            location_strategy=strategy,
            config=HuntConfig(country_code="US", country_name="United States", max_rolls=3),
            initial_proxies=[],
        ):
            collected.append(ev)

    task = asyncio.create_task(_collect())
    for _ in range(6):
        await asyncio.sleep(0)
        if task.done():
            break
        await clock.advance(6.0)
    await task

    roll1_progress = [
        e.data for e in collected if e.event == "roll_progress" and e.data["roll_number"] == 1
    ]
    assert [
        (d["phase"], d.get("stage"), d.get("stage_status")) for d in roll1_progress
    ] == [
        ("creating_proxy", None, None),
        ("warming_up", None, None),
        ("screening_stage", "single_exit", "running"),
        ("screening_stage", "single_exit", "pass"),
        ("screening_stage", "ippure", "running"),
        ("screening_stage", "ippure", "fail"),
    ]
    assert roll1_progress[1]["warmup_seconds"] == 6.0
    assert roll1_progress[3]["ip"] == dc_ip

    roll2_progress = [
        e.data for e in collected if e.event == "roll_progress" and e.data["roll_number"] == 2
    ]
    # Prefix through IPPure pass is strictly ordered; concurrent IP stages each emit running -> end.
    assert [
        (d["phase"], d.get("stage"), d.get("stage_status")) for d in roll2_progress[:6]
    ] == [
        ("creating_proxy", None, None),
        ("warming_up", None, None),
        ("screening_stage", "single_exit", "running"),
        ("screening_stage", "single_exit", "pass"),
        ("screening_stage", "ippure", "running"),
        ("screening_stage", "ippure", "pass"),
    ]
    assert roll2_progress[3]["ip"] == res_ip
    ip_stage_events = [
        (d.get("stage"), d.get("stage_status")) for d in roll2_progress[6:]
    ]
    assert ip_stage_events[:3] == [
        ("proxycheck", "running"),
        ("scamalytics", "running"),
        ("rdap", "running"),
    ]
    assert set(ip_stage_events[3:]) == {
        ("proxycheck", "pass"),
        ("scamalytics", "info"),
        ("rdap", "info"),
    }
    assert collected[-1].event == "hunt_succeeded"


def test_core_modules_have_zero_web_imports() -> None:
    import ast
    from pathlib import Path

    core_dir = Path(__file__).resolve().parents[2] / "src" / "urnetwork_reroll" / "core"
    forbidden = {"fastapi", "starlette", "uvicorn"}
    for py_file in core_dir.glob("*.py"):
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
