"""Test PlaywrightEngine nyata (headless Chromium): SSRF route guard, batas resource, screenshot."""

from pathlib import Path

from playwright.sync_api import Route

from app.crawler.http_crawler import CrawlFetchStatus
from app.crawler.playwright_engine import PlaywrightEngine, evaluate_route_request


def test_evaluate_route_request_blocks_ssrf_and_heavy_resources():
    pub = lambda h, p: ["93.184.216.34"]  # noqa: E731

    ok, reason = evaluate_route_request("https://site.example.com/app.js", "script", resolver=pub)
    assert ok is True and reason is None

    ok_font, r_font = evaluate_route_request(
        "https://site.example.com/a.woff2", "font", resolver=pub
    )
    assert ok_font is False and "font" in (r_font or "")

    ok_ssrf, r_ssrf = evaluate_route_request(
        "http://169.254.169.254/latest/meta-data/", "xhr", resolver=pub
    )
    assert ok_ssrf is False and r_ssrf is not None

    ok_priv, _ = evaluate_route_request(
        "http://corp.example.com/", "document", resolver=lambda h, p: ["10.0.0.1"]
    )
    assert ok_priv is False


def test_playwright_blocks_entry_ssrf_without_launching_browser(tmp_path: Path):
    engine = PlaywrightEngine(
        resolver=lambda h, p: ["127.0.0.1"],
        screenshot_dir=tmp_path,
    )
    for bad in (
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "http://internal.example.com/",
    ):
        res = engine.render(bad)
        assert res.fetch_status == CrawlFetchStatus.SSRF_BLOCKED
        assert res.screenshot_path is None


def test_playwright_real_chromium_route_guard_and_screenshot(tmp_path: Path):
    """Uji nyata Chromium headless: route guard blokir sub-request SSRF + simpan screenshot PNG."""
    html_fixture = """<!doctype html>
    <html>
      <head>
        <title>Kandidat Render Test</title>
        <style>
          @font-face { font-family: TestFont; src: url('https://public-test.example.com/f.woff2'); }
          body { font-family: sans-serif; background: #102030; color: #ffffff; padding: 24px; }
        </style>
      </head>
      <body>
        <h1 id="headline">Judul Awal</h1>
        <iframe src="http://169.254.169.254/latest/meta-data/"></iframe>
        <script>
          document.getElementById('headline').textContent = 'Render JS Berhasil';
          fetch('http://127.0.0.1/internal-secret').catch(() => {});
        </script>
      </body>
    </html>
    """

    def fake_resolver(host: str, port: int) -> list[str]:
        if host == "public-test.example.com":
            return ["93.184.216.34"]
        return ["127.0.0.1"]

    def fulfill_public(route: Route) -> bool:
        if route.request.url.startswith("https://public-test.example.com"):
            route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html_fixture)
            return True
        return False

    engine = PlaywrightEngine(
        resolver=fake_resolver,
        screenshot_dir=tmp_path,
        max_concurrent_pages=2,
    )
    res = engine.render(
        "https://public-test.example.com/",
        take_screenshot=True,
        wait_until="load",
        route_fulfill_hook=fulfill_public,
    )

    assert res.fetch_status == CrawlFetchStatus.OK, f"unexpected error: {res.error}"
    assert res.status_code == 200
    assert res.title == "Kandidat Render Test"
    assert "Render JS Berhasil" in res.html

    # Route guard wajib memblokir sub-request SSRF (metadata iframe + loopback fetch)
    blocked_urls = {b.url for b in res.blocked_requests}
    assert any("169.254.169.254" in u for u in blocked_urls), f"got blocked={blocked_urls}"
    assert any("127.0.0.1" in u for u in blocked_urls), f"got blocked={blocked_urls}"

    # Screenshot PNG nyata tersimpan dan valid
    assert res.screenshot_path is not None
    shot = Path(res.screenshot_path)
    assert shot.exists()
    data = shot.read_bytes()
    assert data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) > 500


def test_playwright_enforces_concurrency_limit(tmp_path: Path):
    engine = PlaywrightEngine(
        resolver=lambda h, p: ["93.184.216.34"],
        screenshot_dir=tmp_path,
        max_concurrent_pages=1,
    )
    # Tahan satu-satunya slot semaphore
    assert engine._semaphore.acquire(blocking=False) is True
    try:
        res = engine.render(
            "https://busy.example.com/",
            slot_acquire_timeout_seconds=0.05,
        )
        assert res.fetch_status == CrawlFetchStatus.RATE_LIMITED
        assert "concurrency limit" in (res.error or "")
    finally:
        engine._semaphore.release()
