"""HTTP Crawler: safe_fetch + robots.txt + rate limit per host + retry/backoff + size cap."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings, get_settings
from app.crawler.robots import RobotsChecker
from app.crawler.safe_fetch import (
    DNSResolutionError,
    RedirectHop,
    ResolverFn,
    ResponseTooLargeError,
    SSRFBlockedError,
    TooManyRedirectsError,
    safe_fetch,
)
from app.discovery.rate_limit import TokenBucketRateLimiter

_RETRYABLE_STATUSES = {429, 502, 503, 504}


def _utcnow() -> datetime:
    return datetime.now(UTC)


class CrawlFetchStatus(StrEnum):
    OK = "ok"
    HTTP_ERROR = "http_error"
    SSRF_BLOCKED = "ssrf_blocked"
    ROBOTS_DISALLOWED = "robots_disallowed"
    TOO_LARGE = "too_large"
    TOO_MANY_REDIRECTS = "too_many_redirects"
    DNS_ERROR = "dns_error"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    RATE_LIMITED = "rate_limited"


@dataclass
class CrawlFetchResult:
    url: str
    final_url: str
    status_code: int | None
    fetch_status: CrawlFetchStatus
    content_type: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""
    body_size: int = 0
    redirect_chain: list[RedirectHop] = field(default_factory=list)
    resolved_ip: str | None = None
    robots_status: str = "checked"
    attempts: int = 0
    elapsed_ms: int = 0
    error: str | None = None
    fetched_at: datetime = field(default_factory=_utcnow)

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class HttpCrawler:
    """HTTP crawler pasif yang menghormati robots.txt, rate limit per host, dan SSRF guard."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        resolver: ResolverFn | None = None,
        robots_checker: RobotsChecker | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._resolver = resolver
        self._clock = clock
        self._sleep = sleep
        self._robots = robots_checker or RobotsChecker(
            settings=self._settings,
            client=client,
            resolver=resolver,
            clock=clock,
        )
        self._host_limiters: dict[str, TokenBucketRateLimiter] = {}
        self._lock = threading.Lock()

    def _get_host_limiter(self, host: str, crawl_delay: float | None) -> TokenBucketRateLimiter:
        rpm = self._settings.crawler_rate_per_host_per_minute
        if crawl_delay and crawl_delay > 0:
            rpm = min(rpm, 60.0 / crawl_delay)
        with self._lock:
            lim = self._host_limiters.get(host)
            if lim is None:
                lim = TokenBucketRateLimiter(
                    max(0.5, rpm), burst=2.0, clock=self._clock, sleep=self._sleep
                )
                self._host_limiters[host] = lim
            return lim

    def fetch(self, url: str, *, max_wait_seconds: float = 5.0) -> CrawlFetchResult:
        started = self._clock()

        # 1. Cek robots.txt (memakai safe_fetch sehingga aman dari SSRF)
        robots = self._robots.check(url)
        if not robots.allowed:
            elapsed = int((self._clock() - started) * 1000)
            status = (
                CrawlFetchStatus.SSRF_BLOCKED
                if robots.status == "ssrf_blocked"
                else CrawlFetchStatus.ROBOTS_DISALLOWED
            )
            return CrawlFetchResult(
                url=url,
                final_url=url,
                status_code=None,
                fetch_status=status,
                robots_status=robots.status,
                attempts=0,
                elapsed_ms=elapsed,
                error=f"blocked by robots check ({robots.status})",
            )

        host = (urlsplit(url).hostname or "").strip(".").lower()
        if host:
            limiter = self._get_host_limiter(host, robots.crawl_delay)
            ok, wait = limiter.acquire(max_wait_seconds=max_wait_seconds)
            if not ok:
                elapsed = int((self._clock() - started) * 1000)
                return CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.RATE_LIMITED,
                    robots_status=robots.status,
                    attempts=0,
                    elapsed_ms=elapsed,
                    error=f"per-host rate limit exceeded (wait {wait:.1f}s)",
                )

        max_attempts = 1 + max(0, self._settings.crawler_max_retries)
        backoff = max(0.0, self._settings.crawler_retry_backoff_seconds)
        last_result: CrawlFetchResult | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                resp = safe_fetch(
                    url,
                    resolver=self._resolver,
                    client=self._client,
                    settings=self._settings,
                )
            except SSRFBlockedError as e:
                return CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.SSRF_BLOCKED,
                    robots_status=robots.status,
                    attempts=attempt,
                    elapsed_ms=int((self._clock() - started) * 1000),
                    error=str(e),
                )
            except ResponseTooLargeError as e:
                return CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.TOO_LARGE,
                    robots_status=robots.status,
                    attempts=attempt,
                    elapsed_ms=int((self._clock() - started) * 1000),
                    error=str(e),
                )
            except TooManyRedirectsError as e:
                return CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.TOO_MANY_REDIRECTS,
                    redirect_chain=e.redirect_chain,
                    robots_status=robots.status,
                    attempts=attempt,
                    elapsed_ms=int((self._clock() - started) * 1000),
                    error=str(e),
                )
            except DNSResolutionError as e:
                return CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.DNS_ERROR,
                    robots_status=robots.status,
                    attempts=attempt,
                    elapsed_ms=int((self._clock() - started) * 1000),
                    error=str(e),
                )
            except httpx.TimeoutException as e:
                last_result = CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.TIMEOUT,
                    robots_status=robots.status,
                    attempts=attempt,
                    elapsed_ms=int((self._clock() - started) * 1000),
                    error=f"timeout: {e}",
                )
                if attempt < max_attempts:
                    self._sleep(backoff * (2 ** (attempt - 1)))
                    continue
                return last_result
            except httpx.HTTPError as e:
                last_result = CrawlFetchResult(
                    url=url,
                    final_url=url,
                    status_code=None,
                    fetch_status=CrawlFetchStatus.NETWORK_ERROR,
                    robots_status=robots.status,
                    attempts=attempt,
                    elapsed_ms=int((self._clock() - started) * 1000),
                    error=f"network error: {type(e).__name__}: {e}",
                )
                if attempt < max_attempts:
                    self._sleep(backoff * (2 ** (attempt - 1)))
                    continue
                return last_result

            # Respons HTTP diterima
            if resp.status_code in _RETRYABLE_STATUSES and attempt < max_attempts:
                self._sleep(backoff * (2 ** (attempt - 1)))
                continue

            fetch_status = (
                CrawlFetchStatus.OK
                if 200 <= resp.status_code < 400
                else (
                    CrawlFetchStatus.RATE_LIMITED
                    if resp.status_code == 429
                    else CrawlFetchStatus.HTTP_ERROR
                )
            )
            return CrawlFetchResult(
                url=url,
                final_url=resp.final_url,
                status_code=resp.status_code,
                fetch_status=fetch_status,
                content_type=resp.content_type,
                headers=resp.headers,
                body=resp.body,
                body_size=len(resp.body),
                redirect_chain=resp.redirect_chain,
                resolved_ip=resp.resolved_ip,
                robots_status=robots.status,
                attempts=attempt,
                elapsed_ms=int((self._clock() - started) * 1000),
                error=None if fetch_status == CrawlFetchStatus.OK else f"HTTP {resp.status_code}",
            )

        assert last_result is not None
        return last_result
