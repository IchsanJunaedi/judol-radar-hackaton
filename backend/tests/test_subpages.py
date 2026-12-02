"""Regresi P1 #16: frontier dipakai untuk satu lompatan /daftar|login same-host."""

from app.core.config import Settings
from app.crawler.http_crawler import CrawlFetchResult, CrawlFetchStatus
from app.crawler.parser import parse_html
from app.workers.subpages import maybe_crawl_operational_subpages


class _FakeCrawler:
    def __init__(self, responses: dict[str, str]) -> None:
        self._responses = responses
        self.fetched: list[str] = []

    def fetch(self, url: str, **kwargs) -> CrawlFetchResult:
        self.fetched.append(url)
        body = self._responses.get(url, "").encode()
        return CrawlFetchResult(
            url=url,
            final_url=url,
            status_code=200,
            fetch_status=CrawlFetchStatus.OK,
            body=body,
        )


LANDING = """<html><head><title>Welcome</title></head><body>
<p>Selamat datang ke portal kami.</p>
<a href="/daftar">Gabung sekarang</a>
<a href="/about">Tentang</a>
</body></html>"""

DAFTAR = """<html><head><title>Daftar Akun</title></head><body>
<form><input name="username"><input name="password" type="password">
<input name="bank"><input name="deposit"></form>
<p>Slot gacor deposit pulsa</p>
</body></html>"""


def test_maybe_crawl_operational_subpages_follows_daftar():
    st = Settings(crawler_follow_operational_subpages=True, crawler_max_operational_subpages=1)
    landing_fetch = CrawlFetchResult(
        url="https://op.example.xyz/",
        final_url="https://op.example.xyz/",
        status_code=200,
        fetch_status=CrawlFetchStatus.OK,
        body=LANDING.encode(),
    )
    landing_parsed = parse_html(LANDING, "https://op.example.xyz/")
    crawler = _FakeCrawler({"https://op.example.xyz/daftar": DAFTAR})

    out = maybe_crawl_operational_subpages(
        landing_fetch=landing_fetch,
        landing_parsed=landing_parsed,
        crawler=crawler,
        settings=st,
    )
    assert out is not None
    assert out.fetch.final_url.endswith("/daftar")
    assert out.parsed.forms
    assert "https://op.example.xyz/daftar" in crawler.fetched


def test_maybe_crawl_skipped_when_landing_already_has_form():
    st = Settings(crawler_follow_operational_subpages=True)
    html = """<html><body><form><input name="deposit"></form></body></html>"""
    fetch = CrawlFetchResult(
        url="https://op.example.xyz/",
        final_url="https://op.example.xyz/",
        status_code=200,
        fetch_status=CrawlFetchStatus.OK,
        body=html.encode(),
    )
    parsed = parse_html(html, "https://op.example.xyz/")
    crawler = _FakeCrawler({})
    assert maybe_crawl_operational_subpages(
        landing_fetch=fetch, landing_parsed=parsed, crawler=crawler, settings=st
    ) is None
    assert crawler.fetched == []
