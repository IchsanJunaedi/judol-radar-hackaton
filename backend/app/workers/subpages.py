"""Satu lompatan BFS dalam host: cari halaman operasional (/daftar, login) bila landing tipis."""

from __future__ import annotations

from dataclasses import dataclass

from app.classify.fp_detector import _has_operator_form
from app.core.config import Settings
from app.crawler.frontier import CrawlFrontier
from app.crawler.http_crawler import CrawlFetchResult, CrawlFetchStatus, HttpCrawler
from app.crawler.parser import ParsedPage, parse_html

_OPERATIONAL_PATH_HINTS = (
    "daftar",
    "register",
    "registrasi",
    "login",
    "sign-up",
    "signup",
    "promo",
    "deposit",
)


@dataclass(frozen=True)
class SubpageCrawlResult:
    fetch: CrawlFetchResult
    parsed: ParsedPage
    extra_urls: tuple[str, ...]


def _landing_weak_for_operator(parsed: ParsedPage) -> bool:
    if _has_operator_form(parsed):
        return False
    text = f"{parsed.title} {parsed.visible_text}".lower()
    if any(h in text for h in ("daftar", "login", "deposit", "slot gacor", "situs slot")):
        return False
    return True


def _score_operational_path(url: str) -> int:
    low = url.lower()
    return sum(2 for hint in _OPERATIONAL_PATH_HINTS if hint in low)


def maybe_crawl_operational_subpages(
    *,
    landing_fetch: CrawlFetchResult,
    landing_parsed: ParsedPage,
    crawler: HttpCrawler,
    settings: Settings,
) -> SubpageCrawlResult | None:
    """Ambil hingga `crawler_max_operational_subpages` halaman same-host bernilai operasional."""
    if not settings.crawler_follow_operational_subpages:
        return None
    if landing_fetch.fetch_status != CrawlFetchStatus.OK:
        return None
    if not _landing_weak_for_operator(landing_parsed):
        return None
    if not landing_parsed.links:
        return None

    ranked = sorted(
        (lk.url for lk in landing_parsed.links if lk.url),
        key=lambda u: (-_score_operational_path(u), u),
    )
    ranked = [u for u in ranked if _score_operational_path(u) > 0]
    if not ranked:
        return None

    budget = max(0, settings.crawler_max_operational_subpages)
    if budget <= 0:
        return None

    frontier = CrawlFrontier(settings=settings, max_depth=1, max_pages=budget + 1)
    for u in ranked[: budget * 3]:
        frontier.add(u, depth=1, source_kind="operational_path")

    best_fetch: CrawlFetchResult | None = None
    best_parsed: ParsedPage | None = None
    tried: list[str] = []

    while budget > 0:
        item = frontier.pop()
        if item is None:
            break
        tried.append(item.url)
        fetch = crawler.fetch(item.url)
        if fetch.fetch_status != CrawlFetchStatus.OK or not fetch.text:
            budget -= 1
            continue
        parsed = parse_html(fetch.text, fetch.final_url)
        if _has_operator_form(parsed) or len(parsed.forms) >= 1:
            best_fetch, best_parsed = fetch, parsed
            break
        budget -= 1

    if best_fetch is None or best_parsed is None:
        return None
    return SubpageCrawlResult(fetch=best_fetch, parsed=best_parsed, extra_urls=tuple(tried))
