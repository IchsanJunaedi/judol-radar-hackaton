"""Unit test untuk RobotsChecker dan HttpCrawler (retry, timeout, size cap, robots, rate limit)."""

import httpx

from app.core.config import Settings
from app.crawler.http_crawler import CrawlFetchStatus, HttpCrawler
from app.crawler.robots import RobotsChecker


def _pub_resolver(host: str, port: int) -> list[str]:
    return ["93.184.216.34"]


def test_robots_checker_parses_disallow_and_caches():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.path == "/robots.txt"
        return httpx.Response(
            200,
            text="User-agent: *\nDisallow: /private/\nCrawl-delay: 2\n",
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        checker = RobotsChecker(client=client, resolver=_pub_resolver)
        d1 = checker.check("https://site.example.com/public")
        d2 = checker.check("https://site.example.com/private/panel")

    assert calls == 1  # ter-cache untuk origin yang sama
    assert d1.allowed is True and d1.crawl_delay == 2.0
    assert d2.allowed is False and d2.status == "disallowed"


def test_robots_checker_404_allows_and_disabled_setting_bypasses():
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, text="not found"))
    ) as client:
        checker = RobotsChecker(client=client, resolver=_pub_resolver)
        dec = checker.check("https://site.example.com/page")
    assert dec.allowed is True and dec.status == "missing_allow"

    disabled = RobotsChecker(settings=Settings(crawler_respect_robots_txt=False))
    assert disabled.check("https://site.example.com/private").status == "disabled"


def test_robots_checker_blocks_ssrf():
    checker = RobotsChecker(resolver=lambda h, p: ["127.0.0.1"])
    dec = checker.check("http://internal.example.com/")
    assert dec.allowed is False and dec.status == "ssrf_blocked"


def test_http_crawler_retries_transient_503_and_succeeds():
    attempts = 0
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        attempts += 1
        if attempts == 1:
            return httpx.Response(503, text="temporary")
        return httpx.Response(200, text="<html>ok</html>", headers={"content-type": "text/html"})

    st = Settings(crawler_max_retries=2, crawler_retry_backoff_seconds=0.5)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        crawler = HttpCrawler(
            settings=st,
            client=client,
            resolver=_pub_resolver,
            sleep=sleeps.append,
        )
        res = crawler.fetch("https://site.example.com/landing")

    assert res.fetch_status == CrawlFetchStatus.OK
    assert res.status_code == 200
    assert res.attempts == 2
    assert sleeps == [0.5]
    assert res.body == b"<html>ok</html>"


def test_http_crawler_handles_timeout_robots_ssrf_and_size_cap():
    sleeps: list[float] = []

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        raise httpx.ReadTimeout("slow server", request=request)

    st = Settings(
        crawler_max_retries=1,
        crawler_retry_backoff_seconds=0.25,
        crawler_max_response_bytes=50,
    )
    with httpx.Client(transport=httpx.MockTransport(timeout_handler)) as client:
        crawler = HttpCrawler(
            settings=st, client=client, resolver=_pub_resolver, sleep=sleeps.append
        )
        res_t = crawler.fetch("https://slow.example.com/")
    assert res_t.fetch_status == CrawlFetchStatus.TIMEOUT
    assert res_t.attempts == 2 and sleeps == [0.25]

    # Size cap tidak di-retry
    def big_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, content=b"X" * 200)

    with httpx.Client(transport=httpx.MockTransport(big_handler)) as client:
        crawler = HttpCrawler(
            settings=st, client=client, resolver=_pub_resolver, sleep=sleeps.append
        )
        res_big = crawler.fetch("https://big.example.com/")
    assert res_big.fetch_status == CrawlFetchStatus.TOO_LARGE and res_big.attempts == 1

    # Robots disallow -> tidak melakukan fetch halaman
    def disallow_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/robots.txt"
        return httpx.Response(200, text="User-agent: *\nDisallow: /\n")

    with httpx.Client(transport=httpx.MockTransport(disallow_handler)) as client:
        crawler = HttpCrawler(settings=st, client=client, resolver=_pub_resolver)
        res_rob = crawler.fetch("https://closed.example.com/home")
    assert res_rob.fetch_status == CrawlFetchStatus.ROBOTS_DISALLOWED and res_rob.attempts == 0

    # SSRF block -> tidak pernah retry
    crawler_ssrf = HttpCrawler(
        settings=Settings(crawler_respect_robots_txt=False),
        resolver=lambda h, p: ["10.0.0.1"],
    )
    res_ssrf = crawler_ssrf.fetch("http://corp.example.com/")
    assert res_ssrf.fetch_status == CrawlFetchStatus.SSRF_BLOCKED and res_ssrf.attempts == 1
