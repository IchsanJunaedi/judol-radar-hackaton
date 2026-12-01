"""Test Playwright di pipeline worker: screenshot masuk evidence + mode render auto/always/never."""

from pathlib import Path

import httpx
from playwright.sync_api import Route

from app.core.config import Settings
from app.crawler.http_crawler import CrawlFetchStatus, HttpCrawler
from app.crawler.playwright_engine import PlaywrightEngine
from app.evidence import EvidenceRecorder
from app.workers import run_analysis_pipeline

HTML_JS_SITE = """<!doctype html>
<html>
  <head><title>Slot Gacor Render Test</title></head>
  <body>
    <h1 id="head">Memuat...</h1>
    <script>
      document.getElementById('head').textContent = 'Slot Gacor Maxwin Deposit Pulsa';
    </script>
  </body>
</html>"""


def _settings(tmp_path: Path, *, mode: str) -> Settings:
    return Settings(
        screenshot_dir=str(tmp_path / "shots"),
        evidence_dir=str(tmp_path / "evidence"),
        playwright_render_mode=mode,
    )


def _fake_engine(tmp_path: Path, resolver, hook) -> PlaywrightEngine:
    engine = PlaywrightEngine(
        resolver=resolver,
        screenshot_dir=tmp_path / "shots",
        max_concurrent_pages=2,
    )
    original_render = engine.render

    def render(url: str, **kwargs):
        kwargs.setdefault("wait_until", "load")
        kwargs["route_fulfill_hook"] = hook
        return original_render(url, **kwargs)

    engine.render = render  # type: ignore[method-assign]
    return engine


def test_pipeline_always_mode_saves_screenshot_into_evidence(tmp_path: Path):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=HTML_JS_SITE, headers={"content-type": "text/html"})

    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731

    def fulfill(route: Route) -> bool:
        if route.request.url.startswith("https://render.example.xyz"):
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML_JS_SITE)
            return True
        return False

    st = _settings(tmp_path, mode="always")
    recorder = EvidenceRecorder(evidence_dir=tmp_path / "evidence", settings=st)
    engine = _fake_engine(tmp_path, pub, fulfill)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = run_analysis_pipeline(
            "https://render.example.xyz/",
            http_crawler=HttpCrawler(client=client, resolver=pub, settings=st),
            playwright_engine=engine,
            dns_query_fn=lambda d, t: [],
            asn_query_fn=lambda q: [],
            tls_fetch_fn=lambda *a: (_ for _ in ()).throw(OSError("skip tls")),
            resolver=pub,
            evidence_recorder=recorder,
            settings=st,
        )

    assert out.render is not None, f"render harus jalan di mode always; notes={out.notes}"
    assert out.engine == "playwright"
    assert out.render.screenshot_path is not None
    assert Path(out.render.screenshot_path).is_file()
    assert out.bundle.screenshot_path is not None

    # Screenshot tersalin ke bundle evidence dan tercatat sebagai artefak
    assert out.files is not None
    assert out.files.screenshot_path is not None
    assert Path(out.files.screenshot_path).is_file()
    assert Path(out.files.screenshot_path).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert out.files.screenshot_sha256 is not None


def test_pipeline_auto_mode_renders_only_when_http_fails(tmp_path: Path):
    calls = {"n": 0}
    plain_html = (
        "<!doctype html><html><head><title>Halaman Statis</title></head>"
        "<body><p>Berita biasa tanpa skrip.</p></body></html>"
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        calls["n"] += 1
        return httpx.Response(200, text=plain_html, headers={"content-type": "text/html"})

    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731
    st = _settings(tmp_path, mode="auto")
    engine = _fake_engine(tmp_path, pub, lambda route: False)

    def boom(*a, **k):
        raise AssertionError("render tidak boleh dipanggil untuk halaman statis yang sukses")

    engine.render = boom  # type: ignore[method-assign]

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = run_analysis_pipeline(
            "https://norender.example.xyz/",
            http_crawler=HttpCrawler(client=client, resolver=pub, settings=st),
            playwright_engine=engine,
            dns_query_fn=lambda d, t: [],
            asn_query_fn=lambda q: [],
            tls_fetch_fn=lambda *a: (_ for _ in ()).throw(OSError("skip")),
            resolver=pub,
            settings=st,
        )

    assert out.render is None
    assert out.engine == "http"
    assert out.fetch.fetch_status == CrawlFetchStatus.OK
    assert calls["n"] >= 1


def test_pipeline_auto_mode_renders_js_shell_page_for_screenshot(tmp_path: Path):
    """Halaman bergaya SPA/judol yang kontennya muncul setelah JS wajib dirender di mode auto."""

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=HTML_JS_SITE, headers={"content-type": "text/html"})

    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731

    def fulfill(route: Route) -> bool:
        if route.request.url.startswith("https://jsshell.example.xyz"):
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML_JS_SITE)
            return True
        return False

    st = _settings(tmp_path, mode="auto")
    recorder = EvidenceRecorder(evidence_dir=tmp_path / "evidence", settings=st)
    engine = _fake_engine(tmp_path, pub, fulfill)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = run_analysis_pipeline(
            "https://jsshell.example.xyz/",
            http_crawler=HttpCrawler(client=client, resolver=pub, settings=st),
            playwright_engine=engine,
            dns_query_fn=lambda d, t: [],
            asn_query_fn=lambda q: [],
            tls_fetch_fn=lambda *a: (_ for _ in ()).throw(OSError("skip")),
            resolver=pub,
            evidence_recorder=recorder,
            settings=st,
        )

    assert out.render is not None
    assert out.engine == "playwright"
    assert out.files is not None and out.files.screenshot_path is not None
    # HTML hasil render (bukan HTML awal) yang dipakai untuk klasifikasi
    assert "Deposit Pulsa" in out.parsed.visible_text or "Slot Gacor" in out.parsed.title


def test_pipeline_does_not_render_when_robots_disallows(tmp_path: Path):
    """Render TIDAK boleh menjadi jalan pintas untuk melewati robots.txt."""

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(
                200, text="User-agent: *\nDisallow: /\n", headers={"content-type": "text/plain"}
            )
        raise AssertionError("halaman tidak boleh di-fetch bila robots melarang")

    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731
    st = _settings(tmp_path, mode="always")
    engine = _fake_engine(tmp_path, pub, lambda route: False)
    engine.render = lambda *a, **k: (_ for _ in ()).throw(AssertionError("tidak boleh render"))  # type: ignore[method-assign]

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = run_analysis_pipeline(
            "https://robots.example.xyz/",
            http_crawler=HttpCrawler(client=client, resolver=pub, settings=st),
            playwright_engine=engine,
            dns_query_fn=lambda d, t: [],
            asn_query_fn=lambda q: [],
            tls_fetch_fn=lambda *a: (_ for _ in ()).throw(OSError("skip")),
            resolver=pub,
            settings=st,
        )

    assert out.fetch.fetch_status == CrawlFetchStatus.ROBOTS_DISALLOWED
    assert out.render is None
    assert out.engine == "http"


def test_pipeline_never_mode_skips_browser(tmp_path: Path):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(503, text="busy")

    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731
    st = _settings(tmp_path, mode="never")
    engine = _fake_engine(tmp_path, pub, lambda route: False)
    engine.render = lambda *a, **k: (_ for _ in ()).throw(AssertionError("tidak boleh render"))  # type: ignore[method-assign]

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        out = run_analysis_pipeline(
            "https://blocked.example.xyz/",
            http_crawler=HttpCrawler(client=client, resolver=pub, settings=st),
            playwright_engine=engine,
            dns_query_fn=lambda d, t: [],
            asn_query_fn=lambda q: [],
            tls_fetch_fn=lambda *a: (_ for _ in ()).throw(OSError("skip")),
            resolver=pub,
            settings=st,
        )

    assert out.render is None
    assert out.engine == "http"
