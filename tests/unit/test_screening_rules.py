"""Unit tests for Residential classification rules and ScreeningPipeline stages."""

from __future__ import annotations

import pytest

from tests.fakes.transport import FakeOutboundTransport
from urnetwork_reroll.core.boundaries import HttpResponse, OutboundTransport, TransportError
from urnetwork_reroll.core.models import StageOutcome
from urnetwork_reroll.core.screening import (
    ECHO_URLS,
    HOME_ISPS,
    IPPURE_URL,
    ScreeningContext,
    ScreeningPipeline,
    ScreeningStage,
    is_residential,
)


def test_legacy_reroll_residential_assertions() -> None:
    """Migrated verbatim from reroll.py L158-162."""
    assert is_residential({"type": "Business", "provider": "Cox Communications Inc."})
    assert not is_residential(
        {"type": "Business", "provider": "Cox Communications Inc."},
        strict=True,
    )
    assert is_residential(
        {"type": "Residential", "isocode": "US", "proxy": "no", "risk": 0},
        strict=True,
    )
    assert not is_residential({"type": "Hosting", "provider": "3xK Tech GmbH"})
    assert not is_residential({"type": "Business", "provider": "RAVNIX LLC"})


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        ({"type": "Residential", "proxy": "no", "risk": 33}, True),
        ({"type": "Residential", "proxy": "no", "risk": 34}, False),
        ({"type": "Residential", "proxy": "yes", "risk": 0}, False),
        ({"type": "Wireless", "provider": "T-Mobile USA", "proxy": "no", "risk": 10}, True),
        ({"type": "Business", "provider": "Charter Communications Inc", "risk": 15}, True),
        ({"type": "Business", "provider": "Spectrum Residential", "risk": 0}, True),
        ({"type": "Business", "provider": "Unknown Datacenter LLC", "risk": 0}, False),
        ({"type": "VPN", "provider": "NordVPN", "proxy": "no", "risk": 0}, False),
    ],
)
def test_v1_baseline_proxycheck_residential_rules(info: dict, expected: bool) -> None:
    assert is_residential(info) is expected


def test_home_isps_allowlist_preserves_all_26_legacy_entries() -> None:
    assert len(HOME_ISPS) == 26
    assert "cox" in HOME_ISPS
    assert "charter" in HOME_ISPS
    assert "spectrum" in HOME_ISPS
    assert "google fiber" in HOME_ISPS
    assert "metronet" in HOME_ISPS


PROXY_URL = "https://tok123.us.proxy.ur.io:443"
CLEAN_IP = "73.42.101.8"


def _stub_echo_probes(
    transport: FakeOutboundTransport,
    responses: list[str | HttpResponse | Exception],
) -> None:
    for url, item in zip(ECHO_URLS, responses, strict=True):
        if isinstance(item, (HttpResponse, Exception)):
            transport.enqueue("GET", url, item)
        else:
            transport.enqueue("GET", url, HttpResponse(status_code=200, text=f"{item}\n"))


def _stub_clean_residential_exit(
    transport: FakeOutboundTransport,
    *,
    ip: str = CLEAN_IP,
    country: str = "US",
    fraud_score: int = 12,
    proxycheck_key: str | None = None,
    proxycheck_type: str = "Residential",
    proxycheck_provider: str = "Comcast Cable Communications",
    proxycheck_risk: int = 0,
    proxycheck_proxy: str = "no",
    scamalytics_score: int = 8,
    scamalytics_risk: str = "low",
    scamalytics_blacklisted: bool = False,
    rdap_port43: str = "whois.arin.net",
) -> None:
    _stub_echo_probes(transport, [ip, ip, ip, ip, ip])
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": ip,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": fraud_score,
            "countryCode": country,
            "asn": 7922,
            "asOrganization": proxycheck_provider,
            "city": "Denver",
            "region": "Colorado",
        },
    )
    pc_url = f"https://proxycheck.io/v2/{ip}?vpn=1&asn=1&risk=1"
    if proxycheck_key:
        pc_url += f"&key={proxycheck_key}"
    transport.set_json_handler(
        "GET",
        pc_url,
        {
            "status": "ok",
            ip: {
                "provider": proxycheck_provider,
                "asn": "AS7922",
                "city": "Denver",
                "region": "Colorado",
                "isocode": country,
                "proxy": proxycheck_proxy,
                "type": proxycheck_type,
                "risk": proxycheck_risk,
                "devices": {"address": 1, "subnet": 9},
            },
        },
    )
    scam_html = (
        '<html><body><pre>{\n'
        f'  "ip": "{ip}",\n'
        f'  "score": "{scamalytics_score}",\n'
        f'  "risk": "{scamalytics_risk}",\n'
        f'  "is_blacklisted_external": {"true" if scamalytics_blacklisted else "false"}\n'
        "}</pre></body></html>"
    )
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{ip}",
        lambda _req, body=scam_html: HttpResponse(status_code=200, text=body),
    )
    transport.set_json_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{ip}",
        {"port43": rdap_port43, "name": "COMCAST-7922", "country": country},
    )


@pytest.mark.asyncio
async def test_pipeline_clean_residential_pass_collects_all_stages_and_diagnostics() -> None:
    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(
        transport,
        fraud_score=85,
        scamalytics_score=90,
        scamalytics_risk="very high",
        scamalytics_blacklisted=True,
        rdap_port43="whois.ripe.net",
    )
    pipeline = ScreeningPipeline(transport)

    report = await pipeline.evaluate(PROXY_URL, target_country="US", run_all_diagnostics=False)

    assert report.passed is True
    assert report.degraded is False
    assert report.exit_drift is False
    assert report.ip == CLEAN_IP
    assert report.observed_ips == [CLEAN_IP]
    assert report.isp == "Comcast Cable Communications"
    assert report.asn == "AS7922"
    assert report.city == "Denver"
    assert report.region == "Colorado"
    assert report.country_code == "US"

    assert report.stages["single_exit"].status == "pass"
    assert report.stages["single_exit"].data["succeeded"] == 5
    assert report.stages["ippure"].status == "pass"
    assert report.stages["proxycheck"].status == "pass"
    assert report.stages["scamalytics"].status == "info"
    assert report.stages["rdap"].status == "info"

    # Diagnostic badges captured without hard-failing in v1.
    assert report.diagnostics.ippure_fraud_score == 85
    assert report.diagnostics.proxycheck_devices_address == 1
    assert report.diagnostics.proxycheck_devices_subnet == 9
    assert report.diagnostics.scamalytics_score == 90
    assert report.diagnostics.scamalytics_risk == "very high"
    assert report.diagnostics.scamalytics_blacklisted is True
    assert report.diagnostics.rdap_port43 == "whois.ripe.net"

    # Verify proxied vs direct routing and RDAP follow_redirects=True.
    for url in ECHO_URLS:
        reqs = transport.requests_for("GET", url)
        assert len(reqs) == 1
        assert reqs[0].proxy_url == PROXY_URL
        assert reqs[0].headers["User-Agent"] == "curl/8.0"

    ippure_reqs = transport.requests_for("GET", IPPURE_URL)
    assert len(ippure_reqs) == 1
    assert ippure_reqs[0].proxy_url == PROXY_URL

    pc_reqs = transport.requests_for("GET", f"https://proxycheck.io/v2/{CLEAN_IP}?vpn=1&asn=1&risk=1")
    assert len(pc_reqs) == 1
    assert pc_reqs[0].proxy_url is None

    rdap_reqs = transport.requests_for("GET", f"https://rdap.arin.net/registry/ip/{CLEAN_IP}")
    assert len(rdap_reqs) == 1
    assert rdap_reqs[0].proxy_url is None
    assert rdap_reqs[0].follow_redirects is True


@pytest.mark.asyncio
async def test_single_exit_lock_passes_with_three_of_five_consistent_probes() -> None:
    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(transport)
    # Override echo probes: 3 succeed with same IP, 2 fail.
    transport._queues.clear()
    _stub_echo_probes(
        transport,
        [
            CLEAN_IP,
            TransportError("timeout"),
            CLEAN_IP,
            HttpResponse(status_code=502, text="bad gateway"),
            CLEAN_IP,
        ],
    )
    pipeline = ScreeningPipeline(transport)

    report = await pipeline.evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is True
    assert report.exit_drift is False
    assert report.stages["single_exit"].status == "pass"
    assert report.stages["single_exit"].data["succeeded"] == 3


@pytest.mark.asyncio
async def test_single_exit_drift_multi_ip_short_circuits_in_hunt_mode() -> None:
    transport = FakeOutboundTransport()
    _stub_echo_probes(
        transport,
        ["73.42.101.8", "73.42.101.8", "185.220.101.4", "73.42.101.8", "73.42.101.8"],
    )
    pipeline = ScreeningPipeline(transport)

    report = await pipeline.evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is False
    assert report.exit_drift is True
    assert report.stages["single_exit"].status == "fail"
    assert report.stages["single_exit"].reason == "multi_exit"
    assert report.observed_ips == ["73.42.101.8", "185.220.101.4"]
    assert "ippure" not in report.stages
    assert "proxycheck" not in report.stages
    assert transport.requests_for("GET", IPPURE_URL) == []


@pytest.mark.asyncio
async def test_single_exit_insufficient_probes_fails_with_exit_drift() -> None:
    transport = FakeOutboundTransport()
    _stub_echo_probes(
        transport,
        [
            CLEAN_IP,
            CLEAN_IP,
            TransportError("timeout"),
            TransportError("timeout"),
            HttpResponse(status_code=503, text="err"),
        ],
    )
    pipeline = ScreeningPipeline(transport)

    report = await pipeline.evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is False
    assert report.exit_drift is True
    assert report.stages["single_exit"].status == "fail"
    assert report.stages["single_exit"].reason == "insufficient_probes"
    assert report.stages["single_exit"].data["succeeded"] == 2
    assert "ippure" not in report.stages


@pytest.mark.asyncio
async def test_hunt_mode_short_circuits_proxycheck_when_ippure_fails() -> None:
    transport = FakeOutboundTransport()
    _stub_echo_probes(transport, [CLEAN_IP] * 5)
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": CLEAN_IP,
            "isResidential": False,
            "isBroadcast": False,
            "fraudScore": 70,
            "countryCode": "US",
            "asOrganization": "DigitalOcean LLC",
        },
    )
    pipeline = ScreeningPipeline(transport)

    report = await pipeline.evaluate(PROXY_URL, target_country="US", run_all_diagnostics=False)

    assert report.passed is False
    assert report.stages["single_exit"].status == "pass"
    assert report.stages["ippure"].status == "fail"
    assert report.stages["ippure"].reason == "not_residential"
    assert report.diagnostics.ippure_fraud_score == 70
    assert "proxycheck" not in report.stages
    assert "scamalytics" not in report.stages
    assert "rdap" not in report.stages
    assert len(transport.requests) == 6  # 5 echo probes + 1 IPPure only


@pytest.mark.asyncio
async def test_inspect_mode_runs_all_diagnostics_despite_exit_drift_and_ippure_failure() -> None:
    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(
        transport,
        ip="45.83.220.11",
        proxycheck_type="Hosting",
        proxycheck_provider="3xK Tech GmbH",
        proxycheck_risk=88,
        scamalytics_score=77,
        scamalytics_risk="high",
        rdap_port43="whois.ripe.net",
    )
    transport._queues.clear()
    _stub_echo_probes(
        transport,
        ["45.83.220.11", "45.83.220.11", "104.28.1.9", "45.83.220.11", "45.83.220.11"],
    )
    transport.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": "45.83.220.11",
            "isResidential": False,
            "isBroadcast": True,
            "fraudScore": 91,
            "countryCode": "DE",
            "asOrganization": "3xK Tech GmbH",
        },
    )
    pipeline = ScreeningPipeline(transport)

    report = await pipeline.evaluate(PROXY_URL, target_country="US", run_all_diagnostics=True)

    assert report.passed is False
    assert report.exit_drift is True
    assert report.observed_ips == ["45.83.220.11", "104.28.1.9"]
    expected_stages = {"single_exit", "ippure", "proxycheck", "scamalytics", "rdap"}
    assert set(report.stages.keys()) == expected_stages
    assert report.stages["single_exit"].status == "fail"
    assert report.stages["ippure"].status == "fail"
    assert report.stages["proxycheck"].status == "fail"
    assert report.stages["scamalytics"].status == "info"
    assert report.stages["rdap"].status == "info"
    assert report.diagnostics.ippure_fraud_score == 91
    assert report.diagnostics.scamalytics_score == 77
    assert report.diagnostics.rdap_port43 == "whois.ripe.net"


@pytest.mark.asyncio
async def test_ippure_rejects_broadcast_country_mismatch_and_403_gracefully() -> None:
    # Broadcast IP
    t1 = FakeOutboundTransport()
    _stub_echo_probes(t1, [CLEAN_IP] * 5)
    t1.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": CLEAN_IP,
            "isResidential": True,
            "isBroadcast": True,
            "fraudScore": 5,
            "countryCode": "US",
        },
    )
    r1 = await ScreeningPipeline(t1).evaluate(
        PROXY_URL,
        target_country="US",
        run_all_diagnostics=False,
    )
    assert r1.passed is False
    assert r1.stages["ippure"].status == "fail"
    assert r1.stages["ippure"].reason == "broadcast_ip"

    # Target country mismatch
    t2 = FakeOutboundTransport()
    _stub_echo_probes(t2, [CLEAN_IP] * 5)
    t2.set_json_handler(
        "GET",
        IPPURE_URL,
        {
            "ip": CLEAN_IP,
            "isResidential": True,
            "isBroadcast": False,
            "fraudScore": 5,
            "countryCode": "CA",
        },
    )
    r2 = await ScreeningPipeline(t2).evaluate(
        PROXY_URL,
        target_country="US",
        run_all_diagnostics=False,
    )
    assert r2.passed is False
    assert r2.stages["ippure"].status == "fail"
    assert r2.stages["ippure"].reason == "country_mismatch"

    # HTTP 403 from IPPure
    t3 = FakeOutboundTransport()
    _stub_echo_probes(t3, [CLEAN_IP] * 5)
    t3.set_handler("GET", IPPURE_URL, lambda _req: HttpResponse(status_code=403, text="Forbidden"))
    r3 = await ScreeningPipeline(t3).evaluate(PROXY_URL, run_all_diagnostics=False)
    assert r3.passed is False
    assert r3.stages["ippure"].status == "error"
    assert r3.stages["ippure"].reason == "http_403"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("pc_response", "expected_reason"),
    [
        (HttpResponse(status_code=429, text='{"status":"denied"}'), "rate_limited"),
        (
            HttpResponse(
                status_code=200,
                text='{"status":"denied","message":"Daily limit reached"}',
            ),
            "api_denied",
        ),
        (TransportError("proxycheck timed out"), "unreachable"),
    ],
)
async def test_proxycheck_degrades_gracefully_without_failing_ippure_passing_exit(
    pc_response: HttpResponse | Exception,
    expected_reason: str,
) -> None:
    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(transport)
    pc_url = f"https://proxycheck.io/v2/{CLEAN_IP}?vpn=1&asn=1&risk=1"
    transport.set_handler("GET", pc_url, lambda _req, r=pc_response: r)

    report = await ScreeningPipeline(transport).evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is True
    assert report.degraded is True
    assert report.stages["proxycheck"].status == "degraded"
    assert report.stages["proxycheck"].reason == expected_reason
    # Still populates ISP/ASN/country from IPPure!
    assert report.isp == "Comcast Cable Communications"
    assert report.country_code == "US"


@pytest.mark.asyncio
async def test_proxycheck_uses_api_key_without_leaking_it_into_report() -> None:
    secret_key = "pc-secret-key-999"
    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(transport, proxycheck_key=secret_key)
    pipeline = ScreeningPipeline(transport, proxycheck_api_key=secret_key)

    report = await pipeline.evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is True
    pc_reqs = transport.requests_for(
        "GET",
        f"https://proxycheck.io/v2/{CLEAN_IP}?vpn=1&asn=1&risk=1&key={secret_key}",
    )
    assert len(pc_reqs) == 1
    assert secret_key not in report.model_dump_json()


@pytest.mark.asyncio
async def test_scamalytics_and_rdap_failures_never_hard_fail_residential_verdict() -> None:
    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(transport)
    transport.set_handler(
        "GET",
        f"https://scamalytics.com/ip/{CLEAN_IP}",
        lambda _req: HttpResponse(status_code=503, text="unavailable"),
    )
    transport.set_handler(
        "GET",
        f"https://rdap.arin.net/registry/ip/{CLEAN_IP}",
        lambda _req: TransportError("rdap timeout"),
    )

    report = await ScreeningPipeline(transport).evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is True
    assert report.degraded is False
    assert report.stages["scamalytics"].status == "error"
    assert report.stages["rdap"].status == "error"
    assert report.diagnostics.scamalytics_score is None
    assert report.diagnostics.rdap_port43 is None


@pytest.mark.asyncio
async def test_pluggable_custom_screening_stage_can_be_composed_into_pipeline() -> None:
    class CustomTagStage:
        name = "custom_tag"
        hard_gate = False
        requires_ip = True

        async def evaluate(
            self,
            context: ScreeningContext,
            transport: OutboundTransport,
        ) -> StageOutcome:
            return StageOutcome(
                stage=self.name,
                status="info",
                data={"tagged_ip": context.resolved_ip},
            )

    assert isinstance(CustomTagStage(), ScreeningStage)

    transport = FakeOutboundTransport()
    _stub_clean_residential_exit(transport)
    pipeline = ScreeningPipeline(transport, extra_stages=[CustomTagStage()])

    report = await pipeline.evaluate(PROXY_URL, run_all_diagnostics=False)

    assert report.passed is True
    assert report.stages["custom_tag"].status == "info"
    assert report.stages["custom_tag"].data == {"tagged_ip": CLEAN_IP}
