"""Checker robots.txt berbasis safe_fetch (hormat robots.txt secara default, bisa dikonfigurasi)."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.core.config import Settings, get_settings
from app.crawler.safe_fetch import (
    DNSResolutionError,
    ResolverFn,
    ResponseTooLargeError,
    SSRFBlockedError,
    TooManyRedirectsError,
    safe_fetch,
)

ROBOTS_MAX_BYTES = 262_144  # 256 KB
MAX_CRAWL_DELAY_SECONDS = 30.0


@dataclass(frozen=True)
class RobotsDecision:
    allowed: bool
    crawl_delay: float | None = None
    status: str = "allowed"


@dataclass
class _CachedRobots:
    parser: RobotFileParser | None
    status: str
    default_allow: bool
    expires_at: float


class RobotsChecker:
    """Ambil, parse, dan cache robots.txt per origin melalui safe_fetch."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        resolver: ResolverFn | None = None,
        cache_ttl_seconds: float = 3600.0,
        allow_on_unreachable: bool = False,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._resolver = resolver
        self._ttl = cache_ttl_seconds
        self._allow_on_unreachable = allow_on_unreachable
        self._clock = clock
        self._cache: dict[tuple[str, str, int], _CachedRobots] = {}
        self._lock = threading.Lock()

    def _fetch_entry(self, scheme: str, host: str, port: int) -> _CachedRobots:
        default_port = 443 if scheme == "https" else 80
        netloc = host if port == default_port else f"{host}:{port}"
        robots_url = f"{scheme}://{netloc}/robots.txt"
        now = self._clock()
        expires = now + self._ttl

        try:
            resp = safe_fetch(
                robots_url,
                timeout=min(self._settings.crawler_timeout_seconds, 10.0),
                max_bytes=ROBOTS_MAX_BYTES,
                max_redirects=3,
                resolver=self._resolver,
                client=self._client,
                settings=self._settings,
            )
        except SSRFBlockedError:
            return _CachedRobots(None, "ssrf_blocked", False, expires)
        except (DNSResolutionError, ResponseTooLargeError, TooManyRedirectsError, httpx.HTTPError):
            return _CachedRobots(
                None,
                "unreachable_allow" if self._allow_on_unreachable else "unreachable_disallow",
                self._allow_on_unreachable,
                now + min(self._ttl, 300.0),
            )

        if resp.status_code in (401, 403):
            return _CachedRobots(None, "forbidden_disallow", False, expires)
        if 400 <= resp.status_code < 500:
            # RFC 9309: 404/410 berarti tidak ada pembatasan robots.txt
            return _CachedRobots(None, "missing_allow", True, expires)
        if resp.status_code >= 500:
            return _CachedRobots(
                None,
                "server_error_allow" if self._allow_on_unreachable else "server_error_disallow",
                self._allow_on_unreachable,
                now + min(self._ttl, 300.0),
            )

        text = resp.body.decode("utf-8", errors="replace")
        rp = RobotFileParser()
        rp.set_url(robots_url)
        rp.parse(text.splitlines())
        return _CachedRobots(rp, "parsed", True, expires)

    def check(self, url: str, *, user_agent: str | None = None) -> RobotsDecision:
        if not self._settings.crawler_respect_robots_txt:
            return RobotsDecision(allowed=True, crawl_delay=None, status="disabled")

        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").strip(".").lower()
        if scheme not in ("http", "https") or not host:
            return RobotsDecision(allowed=False, crawl_delay=None, status="invalid_url")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError:
            return RobotsDecision(allowed=False, crawl_delay=None, status="invalid_url")

        key = (scheme, host, port)
        now = self._clock()
        with self._lock:
            entry = self._cache.get(key)
            if entry is not None and entry.expires_at <= now:
                entry = None

        if entry is None:
            entry = self._fetch_entry(scheme, host, port)
            with self._lock:
                self._cache[key] = entry

        if entry.parser is None:
            return RobotsDecision(
                allowed=entry.default_allow, crawl_delay=None, status=entry.status
            )

        ua = user_agent or self._settings.crawler_user_agent
        allowed = entry.parser.can_fetch(ua, url)
        raw_delay = entry.parser.crawl_delay(ua)
        delay: float | None = None
        if raw_delay is not None:
            try:
                delay = min(MAX_CRAWL_DELAY_SECONDS, max(0.0, float(raw_delay)))
            except (TypeError, ValueError):
                delay = None
        return RobotsDecision(
            allowed=allowed,
            crawl_delay=delay,
            status="allowed" if allowed else "disallowed",
        )
