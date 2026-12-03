import httpx

from app.core.config import Settings
from app.discovery.base import ConfidenceLevel, FetchStatus
from app.discovery.runner import build_default_registry
from app.discovery.sources import (
    BraveSearchSource,
    CrtShSource,
    GoogleCseSource,
    OtxSource,
    UrlhausSource,
)


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ---------- crt.sh ----------
def test_crtsh_parses_wildcards_multiline_and_dedups():
    fixture = [
        {
            "id": 1001,
            "issuer_name": "C=US, O=Let's Encrypt",
            "name_value": "*.slot88.example.com\nslot88.example.com\nadmin@slot88.example.com",
        },
        {
            "id": 1002,
            "issuer_name": "C=US, O=Let's Encrypt",
            "name_value": "promo.slot88.example.com\nSLOT88.EXAMPLE.COM",
        },
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "crt.sh"
        assert request.url.params["q"] == "%.example.com"
        assert request.url.params["output"] == "json"
        return httpx.Response(200, json=fixture)

    with _mock_client(handler) as client:
        src = CrtShSource(client=client)
        res = src.discover("%.example.com", limit=10)

    assert res.fetch_status == FetchStatus.OK
    assert [r.raw_target for r in res.records] == [
        "slot88.example.com",
        "promo.slot88.example.com",
    ]
    assert res.records[0].raw_ref == "https://crt.sh/?id=1001"
    assert res.records[0].method == "ct_log"
    assert res.records[0].confidence == ConfidenceLevel.LEAD.value


def test_crtsh_empty_query_timeout_429_and_bad_json():
    src_no_q = CrtShSource()
    assert src_no_q.discover("").fetch_status == FetchStatus.EMPTY

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with _mock_client(timeout_handler) as client:
        assert CrtShSource(client=client).discover("%.example.com").fetch_status == (
            FetchStatus.TIMEOUT
        )

    with _mock_client(
        lambda r: httpx.Response(429, headers={"Retry-After": "12"}, text="slow down")
    ) as client:
        res = CrtShSource(client=client).discover("%.example.com")
        assert res.fetch_status == FetchStatus.RATE_LIMITED and res.retry_after_seconds == 12.0

    with _mock_client(lambda r: httpx.Response(200, text="<html>502 Bad Gateway</html>")) as client:
        assert CrtShSource(client=client).discover("%.example.com").fetch_status == (
            FetchStatus.PARSE_ERROR
        )


# ---------- OTX ----------
def test_otx_unconfigured_and_search_fixture():
    empty_settings = Settings(otx_api_key="")
    unconf = OtxSource(settings=empty_settings)
    assert unconf.is_configured() is False
    assert unconf.discover("slot").fetch_status == FetchStatus.NOT_CONFIGURED

    secret = "OTX-SECRET-TOKEN-999"
    settings = Settings(otx_api_key=secret)
    fixture = {
        "results": [
            {
                "id": "pulse-abc",
                "name": "Suspicious domains batch",
                "indicators": [
                    {"type": "domain", "indicator": "gacor123.example.org"},
                    {"type": "URL", "indicator": "https://login.gacor123.example.org/app"},
                    {"type": "IPv4", "indicator": "198.51.100.10"},
                    {"type": "FileHash-SHA256", "indicator": "deadbeef"},
                ],
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-OTX-API-KEY"] == secret
        assert "/search/pulses" in request.url.path
        return httpx.Response(200, json=fixture)

    with _mock_client(handler) as client:
        res = OtxSource(settings=settings, client=client).discover("gacor")

    assert res.fetch_status == FetchStatus.OK
    assert [r.raw_target for r in res.records] == [
        "gacor123.example.org",
        "https://login.gacor123.example.org/app",
    ]
    # Aturan domain #4: OTX = threat intel umum, confidence rendah
    assert all(r.confidence == ConfidenceLevel.LOW_GENERAL_THREAT_INTEL.value for r in res.records)
    assert res.records[0].raw_ref == "https://otx.alienvault.com/pulse/pulse-abc"
    assert secret not in str(res)


def test_otx_subscribed_and_quota_exhausted():
    settings = Settings(otx_api_key="key123")

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/pulses/subscribed" in request.url.path
        return httpx.Response(403, text="API daily quota limit exceeded")

    with _mock_client(handler) as client:
        res = OtxSource(settings=settings, client=client).discover(None)
    assert res.fetch_status == FetchStatus.QUOTA_EXHAUSTED and res.quota_remaining == 0


# ---------- URLhaus ----------
def test_urlhaus_recent_and_tag_fixtures():
    unconf = UrlhausSource(settings=Settings(abuse_ch_auth_key=""))
    assert unconf.is_configured() is False
    assert unconf.discover().fetch_status == FetchStatus.NOT_CONFIGURED

    secret = "ABUSECH-SECRET-KEY"
    settings = Settings(abuse_ch_auth_key=secret)
    fixture = {
        "query_status": "ok",
        "urls": [
            {
                "id": "42",
                "url": "http://bad-site.example.net/payload",
                "urlhaus_reference": "https://urlhaus.abuse.ch/url/42/",
                "threat": "malware_download",
                "tags": ["phish"],
            }
        ],
    }

    def recent_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.headers["Auth-Key"] == secret
        assert "/urls/recent/limit/10/" in request.url.path
        return httpx.Response(200, json=fixture)

    with _mock_client(recent_handler) as client:
        res = UrlhausSource(settings=settings, client=client).discover(limit=10)
    assert res.fetch_status == FetchStatus.OK
    assert len(res.records) == 1
    assert res.records[0].raw_target == "http://bad-site.example.net/payload"
    assert res.records[0].raw_ref == "https://urlhaus.abuse.ch/url/42/"
    assert res.records[0].confidence == ConfidenceLevel.LOW_GENERAL_THREAT_INTEL.value
    assert secret not in str(res)

    def tag_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert "/tag/" in request.url.path
        assert b"tag=betting" in request.content
        return httpx.Response(200, json={"query_status": "no_results"})

    with _mock_client(tag_handler) as client:
        res_empty = UrlhausSource(settings=settings, client=client).discover("betting")
    assert res_empty.fetch_status == FetchStatus.EMPTY


# ---------- Search adapters (Brave + Google CSE) ----------
def test_brave_search_fixture_and_quota():
    assert BraveSearchSource(settings=Settings(brave_search_api_key="")).is_configured() is False

    secret = "BRAVE-SECRET-777"
    settings = Settings(brave_search_api_key=secret)
    fixture = {
        "web": {
            "results": [
                {"url": "https://slot-demo.example.com/", "title": "Demo Slot"},
                {"url": "https://berita.example.id/artikel-judol", "title": "Berita"},
            ]
        }
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Subscription-Token"] == secret
        assert request.url.params["q"] == "slot gacor"
        return httpx.Response(200, json=fixture, headers={"X-RateLimit-Remaining": "42"})

    with _mock_client(handler) as client:
        res = BraveSearchSource(settings=settings, client=client).discover("slot gacor", limit=5)

    assert res.fetch_status == FetchStatus.OK
    assert res.quota_remaining == 42
    assert len(res.records) == 2
    assert res.records[0].raw_ref == "brave_search:q=slot gacor#rank=1"
    assert secret not in str(res)


def test_google_cse_fixture_never_leaks_api_key():
    assert (
        GoogleCseSource(settings=Settings(google_cse_api_key="k", google_cse_cx="")).is_configured()
        is False
    )

    secret = "GOOGLE-CSE-SECRET-KEY-555"
    settings = Settings(google_cse_api_key=secret, google_cse_cx="cx-123")
    fixture = {
        "items": [
            {"link": "https://togel-example.org/daftar", "title": "Togel"},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["key"] == secret
        assert request.url.params["cx"] == "cx-123"
        return httpx.Response(200, json=fixture)

    with _mock_client(handler) as client:
        res = GoogleCseSource(settings=settings, client=client).discover("togel", limit=5)

    assert res.fetch_status == FetchStatus.OK
    assert res.records[0].raw_target == "https://togel-example.org/daftar"
    assert secret not in (res.raw_ref or "")
    assert secret not in str(res)

    with _mock_client(
        lambda r: httpx.Response(403, json={"error": {"message": "Daily Limit Exceeded"}})
    ) as client:
        res_q = GoogleCseSource(settings=settings, client=client).discover("togel")
    assert res_q.fetch_status == FetchStatus.QUOTA_EXHAUSTED
    assert secret not in (res_q.error or "")


def test_build_default_registry_registers_all_adapters():
    settings = Settings(
        otx_api_key="",
        abuse_ch_auth_key="",
        brave_search_api_key="",
        context_dev_api_key="",
        google_cse_api_key="",
        google_cse_cx="",
    )
    reg = build_default_registry(settings=settings)
    assert set(reg.list_names()) == {
        "crtsh",
        "otx",
        "urlhaus",
        "searxng",
        "provider_discovery",
        "twitter_x",
        "brave_search",
        "context_dev",
        "google_cse",
    }
    # Tanpa API key, hanya crt.sh yang siap jalan
    assert [s.name for s in reg.configured_sources()] == ["crtsh"]
