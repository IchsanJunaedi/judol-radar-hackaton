"""Provider Fingerprint Analyzer: deteksi indikator teknis & konten provider game."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from bs4 import BeautifulSoup

from app.crawler.parser import ParsedPage
from app.providers.registry import PROVIDER_REGISTRY, ProviderProfile

if TYPE_CHECKING:
    from app.ads.analyzer import AdAnalysisReport


@dataclass(frozen=True)
class ProviderMatch:
    provider_slug: str
    provider_name: str
    confidence: str  # low | medium | high
    technical_hits: list[str] = field(default_factory=list)
    content_hits: list[str] = field(default_factory=list)


@dataclass
class ProviderFingerprintReport:
    matches: list[ProviderMatch] = field(default_factory=list)
    detected_providers: list[str] = field(default_factory=list)
    highest_confidence: str | None = None
    technical_match_count: int = 0


_CONF_RANK = {"low": 1, "medium": 2, "high": 3}


def _match_profile(
    profile: ProviderProfile,
    *,
    resource_urls: list[str],
    raw_html_lower: str,
    text_lower: str,
) -> ProviderMatch | None:
    tech_hits: list[str] = []
    seen_tech: set[str] = set()

    def _add_tech(label: str) -> None:
        if label not in seen_tech and len(tech_hits) < 8:
            seen_tech.add(label)
            tech_hits.append(label)

    for url in resource_urls:
        u = url.lower()
        for dom in profile.asset_domains:
            if dom in u:
                _add_tech(f"asset_domain:{dom}")
        for pat in profile.url_patterns:
            if pat in u:
                _add_tech(f"url_pattern:{pat}")

    if raw_html_lower:
        for dom in profile.asset_domains:
            if dom in raw_html_lower:
                _add_tech(f"html_asset:{dom}")
        for pat in profile.url_patterns:
            if pat in raw_html_lower:
                _add_tech(f"html_pattern:{pat}")

    content_hits: list[str] = []
    if profile.display_name.lower() in text_lower:
        content_hits.append(f"name:{profile.display_name}")
    for game in profile.game_titles:
        if game in text_lower:
            content_hits.append(f"game:{game}")

    if not tech_hits and not content_hits:
        return None

    if any(t.startswith(("asset_domain:", "url_pattern:")) for t in tech_hits):
        confidence = "high"
    elif tech_hits or len(content_hits) >= 2:
        confidence = "medium"
    else:
        confidence = "low"

    return ProviderMatch(
        provider_slug=profile.slug,
        provider_name=profile.display_name,
        confidence=confidence,
        technical_hits=tech_hits,
        content_hits=content_hits[:8],
    )


def _loaded_resource_blob(raw_html: str) -> str:
    """Teks dari resource yang benar-benar dimuat: src iframe/script + isi script inline.

    Sengaja tidak memindai seluruh dokumen: `<a href="https://pragmaticplay.com">` hanyalah
    tautan rujukan (artikel review/berita), bukan bukti game provider dimuat halaman.
    """
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html[:200_000], "html.parser")
    parts: list[str] = []
    for frame in soup.find_all("iframe"):
        src = str(frame.get("src") or "").strip()
        if src:
            parts.append(src)
    for script in soup.find_all("script"):
        src = str(script.get("src") or "").strip()
        if src:
            parts.append(src)
        body = script.string or ""
        if body:
            parts.append(body[:20_000])
    return "\n".join(parts).lower()


def analyze_provider_fingerprints(
    parsed: ParsedPage,
    *,
    raw_html: str = "",
    ad_report: AdAnalysisReport | None = None,
) -> ProviderFingerprintReport:
    # Aset teknis = resource yang benar-benar DI-LOAD halaman (iframe, script, iklan).
    # Link anchor ke situs vendor (mis. artikel review yang menautkan pragmaticplay.com)
    # sengaja tidak dihitung: itu referensi, bukan bukti integrasi operator (audit P1 #9).
    resource_urls: list[str] = [
        *(f.src for f in parsed.iframes if f.src),
        *(s.src for s in parsed.scripts if s.src),
    ]
    if ad_report is not None:
        resource_urls.extend(item.url for item in ad_report.items)

    raw_html_lower = _loaded_resource_blob(raw_html)
    text_lower = f"{parsed.title}\n{parsed.visible_text}".lower()

    matches: list[ProviderMatch] = []
    for profile in PROVIDER_REGISTRY:
        m = _match_profile(
            profile,
            resource_urls=resource_urls,
            raw_html_lower=raw_html_lower,
            text_lower=text_lower,
        )
        if m is not None:
            matches.append(m)

    highest = max(matches, key=lambda m: _CONF_RANK[m.confidence]).confidence if matches else None
    tech_count = sum(len(m.technical_hits) for m in matches)
    return ProviderFingerprintReport(
        matches=matches,
        detected_providers=[m.provider_name for m in matches],
        highest_confidence=highest,
        technical_match_count=tech_count,
    )
