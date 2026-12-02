"""Redirect Tracker: rangkuman rantai redirect HTTP + sinyal meta-refresh & JS redirect pasif."""

from dataclasses import dataclass, field

from app.core.normalize import InvalidTarget, normalize
from app.crawler.safe_fetch import RedirectHop


@dataclass(frozen=True)
class RedirectSummary:
    initial_url: str
    final_url: str
    hops: tuple[RedirectHop, ...] = ()
    hop_count: int = 0
    domains_visited: tuple[str, ...] = ()
    crossed_registrable_domain: bool = False
    meta_refresh_url: str | None = None
    js_redirect_urls: tuple[str, ...] = field(default_factory=tuple)


def _safe_registrable(url: str) -> str | None:
    try:
        return normalize(url).registrable_domain
    except InvalidTarget:
        return None


def analyze_redirects(
    initial_url: str,
    final_url: str,
    hops: list[RedirectHop] | tuple[RedirectHop, ...] = (),
    *,
    meta_refresh_url: str | None = None,
    js_redirect_urls: list[str] | tuple[str, ...] = (),
) -> RedirectSummary:
    """Bangun ringkasan redirect chain termasuk deteksi perpindahan antar registrable domain."""
    urls = [initial_url, *(h.location for h in hops), final_url]
    domains: list[str] = []
    for u in urls:
        reg = _safe_registrable(u)
        if reg and reg not in domains:
            domains.append(reg)

    return RedirectSummary(
        initial_url=initial_url,
        final_url=final_url,
        hops=tuple(hops),
        hop_count=len(hops),
        domains_visited=tuple(domains),
        crossed_registrable_domain=len(domains) > 1,
        meta_refresh_url=meta_refresh_url,
        js_redirect_urls=tuple(dict.fromkeys(js_redirect_urls)),
    )
