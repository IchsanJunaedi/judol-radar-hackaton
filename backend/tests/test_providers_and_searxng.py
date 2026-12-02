import json

import httpx

from app.classify import classify_page
from app.core.config import Settings
from app.crawler.parser import parse_html
from app.discovery.base import FetchStatus
from app.discovery.runner import build_default_registry
from app.discovery.sources.provider import ProviderDiscoverySource
from app.discovery.sources.search import SearxngSource
from app.evidence import build_evidence_bundle
from app.providers import analyze_provider_fingerprints, resolve_provider


def test_searxng_not_configured():
    src = SearxngSource(settings=Settings(searxng_base_url=""))
    assert src.is_configured() is False
    res = src.discover("slot gacor")
    assert res.fetch_status == FetchStatus.NOT_CONFIGURED


def test_searxng_parses_results_with_mock_transport():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/search"
        assert req.url.params["format"] == "json"
        return httpx.Response(
            200,
            json={
                "results": [
                    {"url": "https://brand77.com/daftar", "title": "Slot", "engine": "duckduckgo"},
                    {"url": "https://brand77.com/daftar", "title": "Dup", "engine": "qwant"},
                    {"url": "https://dewa88.xyz/", "title": "PG", "engine": "brave"},
                ]
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    src = SearxngSource(settings=Settings(searxng_base_url="http://searxng:8080"), client=client)
    assert src.is_configured() is True
    res = src.discover("Pragmatic Play slot", limit=10)
    assert res.fetch_status == FetchStatus.OK
    assert [r.raw_target for r in res.records] == [
        "https://brand77.com/daftar",
        "https://dewa88.xyz/",
    ]


def test_provider_registry_and_discovery():
    assert [p.slug for p in resolve_provider("Pragmatic Play")] == ["pragmatic_play"]
    assert [p.slug for p in resolve_provider("pgsoft")] == ["pg_soft"]
    assert len(resolve_provider(None)) == 5
    assert resolve_provider("unknown_xyz") == []

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            text=json.dumps(
                {"results": [{"url": "https://olympus77.xyz/login", "title": "Olympus"}]}
            ),
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    st = Settings(searxng_base_url="http://searxng:8080")
    src = ProviderDiscoverySource(settings=st, client=client)
    assert src.is_configured() is True
    res = src.discover("Habanero", limit=5)
    assert res.fetch_status == FetchStatus.OK
    assert res.records[0].raw_target == "https://olympus77.xyz/login"
    assert res.records[0].metadata["provider"] == "habanero"


def test_default_registry_includes_searxng_and_provider_discovery():
    reg = build_default_registry(Settings(searxng_base_url=""))
    names = reg.list_names()
    assert "searxng" in names
    assert "provider_discovery" in names


def test_provider_fingerprint_technical_vs_news_fp():
    html_operator = """
    <html><head><title>DEWA77 - Slot Gacor</title></head><body>
      <iframe src="https://demogamesfree.pragmaticplay.net/gs2c/html5Game.do?symbol=vs20olympgate"></iframe>
      <p>Daftar akun baru dan deposit QRIS sekarang.</p>
    </body></html>
    """
    parsed_op = parse_html(html_operator, "https://dewa77.xyz/")
    rep_op = analyze_provider_fingerprints(parsed_op, raw_html=html_operator)
    assert "Pragmatic Play" in rep_op.detected_providers
    assert rep_op.highest_confidence == "high"
    assert rep_op.technical_match_count >= 1

    cls_op = classify_page(parsed_op, provider_report=rep_op)
    assert cls_op.risk_score >= 30.0
    assert any("Pragmatic Play" in r for r in cls_op.reasons)

    bundle = build_evidence_bundle(parsed=parsed_op, classification=cls_op, provider_report=rep_op)
    assert bundle.provider_fingerprints is not None
    assert "Pragmatic Play" in bundle.provider_fingerprints["detected_providers"]

    html_news = """
    <html><head><title>Berita Nasional: Bahaya Judi Online</title></head><body>
      <article>
        <p>Komdigi bersama kepolisian melaporkan maraknya situs yang menyebut Gates of Olympus
        dari Pragmatic Play. Redaksi dan wartawan menyampaikan artikel edukasi bahaya
        judi online.</p>
      </article>
    </body></html>
    """
    parsed_news = parse_html(html_news, "https://news.example.com/artikel-1")
    rep_news = analyze_provider_fingerprints(parsed_news, raw_html=html_news)
    assert rep_news.technical_match_count == 0
    cls_news = classify_page(parsed_news, provider_report=rep_news)
    assert cls_news.suspected_operator is False
    assert cls_news.risk_score < cls_op.risk_score
