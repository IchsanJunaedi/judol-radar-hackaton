"""Playwright Browser Engine: context terisolasi, route guard SSRF, batas resource, screenshot.

Aturan keamanan wajib:
- Context terisolasi per render: accept_downloads=False, permissions=[], tanpa storage bersama.
- page.route("**/*") menerapkan validator SSRF yang sama (validate_url_and_resolve) ke semua
  navigasi & sub-resource (iframe, script, XHR, fetch, image, stylesheet).
- Batasi resource berat (media/font default diblokir) dan jumlah halaman bersamaan (Semaphore).
"""

import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from app.core.config import Settings, get_settings
from app.crawler.http_crawler import CrawlFetchStatus
from app.crawler.safe_fetch import (
    DNSResolutionError,
    ResolverFn,
    SSRFBlockedError,
    validate_url_and_resolve,
)

DEFAULT_BLOCKED_RESOURCE_TYPES = frozenset({"media", "font"})
_SAFE_FILENAME_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_LAUNCH_ARGS = [
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--no-first-run",
    "--disable-extensions",
    "--disable-background-networking",
]

# Hook opsional untuk pengujian offline (hanya dipanggil SETELAH SSRF guard meloloskan request).
RouteFulfillHook = Callable[[Route], bool]


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class BlockedRequest:
    url: str
    resource_type: str
    reason: str


@dataclass
class BrowserRenderResult:
    url: str
    final_url: str
    status_code: int | None
    fetch_status: CrawlFetchStatus
    title: str = ""
    html: str = ""
    screenshot_path: str | None = None
    blocked_requests: list[BlockedRequest] = field(default_factory=list)
    observed_requests: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    error: str | None = None
    rendered_at: datetime = field(default_factory=_utcnow)


def evaluate_route_request(
    url: str,
    resource_type: str,
    *,
    allowed_ports: tuple[int, ...] = (80, 443),
    blocked_resource_types: frozenset[str] = DEFAULT_BLOCKED_RESOURCE_TYPES,
    resolver: ResolverFn | None = None,
) -> tuple[bool, str | None]:
    """Keputusan murni route guard: return (izinkan, alasan_blokir)."""
    if resource_type in blocked_resource_types:
        return False, f"blocked resource type '{resource_type}'"
    try:
        validate_url_and_resolve(url, allowed_ports=allowed_ports, resolver=resolver)
    except SSRFBlockedError as e:
        return False, e.reason
    except DNSResolutionError as e:
        return False, f"dns error: {e.reason}"
    return True, None


_POPUP_CLOSE_SELECTORS: tuple[str, ...] = (
    'button[aria-label*="close" i]',
    'button[aria-label*="tutup" i]',
    'button:has-text("×")',
    'button:has-text("Tutup")',
    'button:has-text("Close")',
    '[class*="modal"] [class*="close" i]',
    '[class*="popup"] [class*="close" i]',
)


def _dismiss_popup_overlays(page: Any) -> None:
    """Tutup popup/modal iklan umum secara best-effort sebelum screenshot."""
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass
    clicked = 0
    for sel in _POPUP_CLOSE_SELECTORS:
        if clicked >= 2:
            break
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=200):
                loc.click(timeout=300)
                clicked += 1
        except Exception:
            continue


class PlaywrightEngine:
    """Mesin render Chromium dengan isolasi context, SSRF route guard, dan concurrency cap."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        resolver: ResolverFn | None = None,
        blocked_resource_types: frozenset[str] = DEFAULT_BLOCKED_RESOURCE_TYPES,
        max_concurrent_pages: int | None = None,
        screenshot_dir: Path | str | None = None,
        max_html_chars: int = 500_000,
    ) -> None:
        self._settings = settings or get_settings()
        self._resolver = resolver
        self._blocked_types = blocked_resource_types
        self._max_concurrent = max(
            1,
            max_concurrent_pages
            if max_concurrent_pages is not None
            else self._settings.playwright_max_concurrent_pages,
        )
        self._semaphore = threading.Semaphore(self._max_concurrent)
        self._screenshot_dir = Path(screenshot_dir or self._settings.screenshot_dir)
        self._max_html_chars = max_html_chars

    def _build_screenshot_path(self, host: str) -> Path:
        self._screenshot_dir.mkdir(parents=True, exist_ok=True)
        safe_host = _SAFE_FILENAME_RE.sub("_", host).strip("_")[:80] or "page"
        ts = _utcnow().strftime("%Y%m%dT%H%M%S_%f")
        return self._screenshot_dir / f"{safe_host}_{ts}.png"

    def render(
        self,
        url: str,
        *,
        take_screenshot: bool = True,
        full_page_screenshot: bool = False,
        wait_until: str = "domcontentloaded",
        timeout_ms: int | None = None,
        slot_acquire_timeout_seconds: float = 10.0,
        route_fulfill_hook: RouteFulfillHook | None = None,
    ) -> BrowserRenderResult:
        started = time.monotonic()

        # 1. Validasi URL awal sebelum meluncurkan browser
        try:
            target = validate_url_and_resolve(
                url,
                allowed_ports=self._settings.crawler_allowed_ports,
                resolver=self._resolver,
            )
        except SSRFBlockedError as e:
            return BrowserRenderResult(
                url=url,
                final_url=url,
                status_code=None,
                fetch_status=CrawlFetchStatus.SSRF_BLOCKED,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                error=str(e),
            )
        except DNSResolutionError as e:
            return BrowserRenderResult(
                url=url,
                final_url=url,
                status_code=None,
                fetch_status=CrawlFetchStatus.DNS_ERROR,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                error=str(e),
            )

        # 2. Batasi jumlah halaman browser bersamaan (hemat RAM)
        if not self._semaphore.acquire(timeout=slot_acquire_timeout_seconds):
            return BrowserRenderResult(
                url=url,
                final_url=url,
                status_code=None,
                fetch_status=CrawlFetchStatus.RATE_LIMITED,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                error=f"browser concurrency limit reached (max {self._max_concurrent})",
            )

        blocked: list[BlockedRequest] = []
        observed: list[str] = []
        eff_timeout = timeout_ms if timeout_ms is not None else self._settings.playwright_timeout_ms

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, args=_LAUNCH_ARGS)
                context = None
                try:
                    context = browser.new_context(
                        accept_downloads=False,
                        permissions=[],
                        user_agent=self._settings.crawler_user_agent,
                        viewport={"width": 1280, "height": 800},
                        ignore_https_errors=False,
                    )
                    page = context.new_page()
                    page.set_default_timeout(eff_timeout)
                    page.set_default_navigation_timeout(eff_timeout)

                    def _handle_route(route: Route) -> None:
                        req = route.request
                        allowed, reason = evaluate_route_request(
                            req.url,
                            req.resource_type,
                            allowed_ports=self._settings.crawler_allowed_ports,
                            blocked_resource_types=self._blocked_types,
                            resolver=self._resolver,
                        )
                        if not allowed:
                            blocked.append(
                                BlockedRequest(
                                    url=req.url,
                                    resource_type=req.resource_type,
                                    reason=reason or "blocked",
                                )
                            )
                            route.abort("blockedbyclient")
                            return

                        observed.append(req.url)
                        if route_fulfill_hook is not None and route_fulfill_hook(route):
                            return
                        route.continue_()

                    page.route("**/*", _handle_route)

                    response: Any = page.goto(
                        target.url, wait_until=wait_until, timeout=eff_timeout
                    )
                    status_code = response.status if response is not None else None
                    final_url = page.url
                    title = page.title()
                    html = (page.content() or "")[: self._max_html_chars]

                    screenshot_path: str | None = None
                    if take_screenshot:
                        _dismiss_popup_overlays(page)
                        shot_file = self._build_screenshot_path(target.host)
                        page.screenshot(path=str(shot_file), full_page=full_page_screenshot)
                        screenshot_path = str(shot_file)

                    fetch_status = (
                        CrawlFetchStatus.OK
                        if (status_code is None or 200 <= status_code < 400)
                        else CrawlFetchStatus.HTTP_ERROR
                    )
                    return BrowserRenderResult(
                        url=url,
                        final_url=final_url,
                        status_code=status_code,
                        fetch_status=fetch_status,
                        title=title[:300],
                        html=html,
                        screenshot_path=screenshot_path,
                        blocked_requests=blocked,
                        observed_requests=observed,
                        elapsed_ms=int((time.monotonic() - started) * 1000),
                        error=(
                            None if fetch_status == CrawlFetchStatus.OK else f"HTTP {status_code}"
                        ),
                    )
                finally:
                    if context is not None:
                        context.close()
                    browser.close()
        except PlaywrightTimeoutError as e:
            return BrowserRenderResult(
                url=url,
                final_url=url,
                status_code=None,
                fetch_status=CrawlFetchStatus.TIMEOUT,
                blocked_requests=blocked,
                observed_requests=observed,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                error=f"playwright timeout: {e}",
            )
        except PlaywrightError as e:
            return BrowserRenderResult(
                url=url,
                final_url=url,
                status_code=None,
                fetch_status=CrawlFetchStatus.NETWORK_ERROR,
                blocked_requests=blocked,
                observed_requests=observed,
                elapsed_ms=int((time.monotonic() - started) * 1000),
                error=f"playwright error: {e}",
            )
        finally:
            self._semaphore.release()
