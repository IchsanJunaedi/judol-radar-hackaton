"""Ad Intelligence Pasif — analisis DOM/iframe/script/redirect tanpa klik iklan otomatis.

Aturan domain wajib:
- Pasif saja (tanpa klik otomatis, tanpa click fraud).
- Bedakan iklan vs analytics vs CDN/infra pihak ketiga.
- Situs penayang iklan != operator judol; landing page tujuan dianalisis terpisah sebagai lead.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from urllib.parse import urlsplit

from app.core.normalize import InvalidTarget, normalize
from app.crawler.parser import ParsedPage
from app.crawler.redirect import RedirectSummary


class ThirdPartyCategory(StrEnum):
    AD_NETWORK = "ad_network"
    ANALYTICS = "analytics"
    CDN_INFRA = "cdn_infra"
    AD_LANDING_LEAD = "ad_landing_lead"
    THIRD_PARTY_OTHER = "third_party_other"


_ANALYTICS_DOMAINS = {
    "google-analytics.com",
    "googletagmanager.com",
    "clarity.ms",
    "hotjar.com",
    "histats.com",
    "statcounter.com",
    "mixpanel.com",
    "segment.com",
    "segment.io",
    "amplitude.com",
    "matomo.cloud",
    "plausible.io",
    "newrelic.com",
    "nr-data.net",
    "sentry.io",
    "facebook.net",
    "mc.yandex.ru",
    "yandex.ru",
    "scorecardresearch.com",
    "quantserve.com",
}

_CDN_INFRA_DOMAINS = {
    "cloudflare.com",
    "cdnjs.cloudflare.com",
    "jsdelivr.net",
    "unpkg.com",
    "googleapis.com",
    "gstatic.com",
    "googleusercontent.com",
    "bootstrapcdn.com",
    "jquery.com",
    "wp.com",
    "akamaihd.net",
    "fastly.net",
    "cloudfront.net",
    "fontawesome.com",
    "recaptcha.net",
    "hcaptcha.com",
    "turnstile.cloudflare.com",
    "gravatar.com",
}

_AD_NETWORK_DOMAINS = {
    "doubleclick.net",
    "googlesyndication.com",
    "googleadservices.com",
    "adservice.google.com",
    "adsterra.com",
    "highperformanceformat.com",
    "profitablecpmrate.com",
    "propellerads.com",
    "monetag.com",
    "popads.net",
    "popcash.net",
    "exoclick.com",
    "mgid.com",
    "taboola.com",
    "outbrain.com",
    "juicyads.com",
    "adskeeper.com",
    "clickadu.com",
    "hilltopads.com",
    "trafficjunky.net",
    "adnxs.com",
    "criteo.com",
    "criteo.net",
    "pubmatic.com",
    "rubiconproject.com",
    "openx.net",
}

# Ukuran banner iklan IAB umum (lebar x tinggi)
_IAB_BANNER_SIZES = {
    (728, 90),
    (300, 250),
    (320, 50),
    (320, 100),
    (160, 600),
    (300, 600),
    (468, 60),
    (970, 90),
    (970, 250),
}

_AD_PATH_HINTS = (
    "/ads/",
    "/ad/",
    "/banner",
    "/click",
    "/redirect",
    "/go/",
    "/out/",
    "aff_id=",
    "ref=",
)


@dataclass(frozen=True)
class ClassifiedThirdPartyUrl:
    url: str
    host: str
    registrable_domain: str
    category: ThirdPartyCategory
    source_element: str  # iframe | script | banner_link | ad_link | redirect
    reason: str


@dataclass
class AdAnalysisReport:
    page_url: str
    page_registrable_domain: str | None
    items: list[ClassifiedThirdPartyUrl] = field(default_factory=list)
    ad_network_domains: list[str] = field(default_factory=list)
    analytics_domains: list[str] = field(default_factory=list)
    cdn_domains: list[str] = field(default_factory=list)
    landing_leads: list[str] = field(default_factory=list)
    publisher_likely: bool = False
    notes: list[str] = field(default_factory=list)


def _matches_domain_set(host: str, reg: str, domain_set: set[str]) -> bool:
    return (
        host in domain_set or reg in domain_set or any(host.endswith(f".{d}") for d in domain_set)
    )


def _is_iab_banner(width: int | None, height: int | None) -> bool:
    return width is not None and height is not None and (width, height) in _IAB_BANNER_SIZES


def classify_third_party_url(
    url: str,
    *,
    page_registrable_domain: str | None,
    source_element: str,
    in_ad_container: bool = False,
    is_clickable_banner: bool = False,
    width: int | None = None,
    height: int | None = None,
) -> ClassifiedThirdPartyUrl | None:
    """Klasifikasikan satu URL pihak ketiga menjadi ad_network/analytics/cdn/landing_lead/other."""
    try:
        norm = normalize(url)
    except InvalidTarget:
        return None

    # Abaikan URL internal (same registrable domain)
    if page_registrable_domain and norm.registrable_domain == page_registrable_domain:
        return None

    host = norm.host
    reg = norm.registrable_domain

    if _matches_domain_set(host, reg, _ANALYTICS_DOMAINS):
        return ClassifiedThirdPartyUrl(
            url=norm.url,
            host=host,
            registrable_domain=reg,
            category=ThirdPartyCategory.ANALYTICS,
            source_element=source_element,
            reason=f"matched analytics domain ({reg})",
        )

    if _matches_domain_set(host, reg, _CDN_INFRA_DOMAINS):
        return ClassifiedThirdPartyUrl(
            url=norm.url,
            host=host,
            registrable_domain=reg,
            category=ThirdPartyCategory.CDN_INFRA,
            source_element=source_element,
            reason=f"matched CDN/infra domain ({reg})",
        )

    if _matches_domain_set(host, reg, _AD_NETWORK_DOMAINS):
        return ClassifiedThirdPartyUrl(
            url=norm.url,
            host=host,
            registrable_domain=reg,
            category=ThirdPartyCategory.AD_NETWORK,
            source_element=source_element,
            reason=f"matched known ad network ({reg})",
        )

    low_url = norm.url.lower()
    path_query = f"{urlsplit(low_url).path}?{urlsplit(low_url).query}"
    has_ad_path = any(hint in path_query for hint in _AD_PATH_HINTS)

    if (
        is_clickable_banner
        or in_ad_container
        or _is_iab_banner(width, height)
        or source_element == "redirect"
        or (source_element == "iframe" and (width or height))
        or has_ad_path
    ):
        reasons: list[str] = []
        if is_clickable_banner:
            reasons.append("clickable image banner")
        if in_ad_container:
            reasons.append("inside ad container")
        if _is_iab_banner(width, height):
            reasons.append(f"IAB banner size {width}x{height}")
        if source_element == "redirect":
            reasons.append("cross-domain redirect destination")
        if has_ad_path:
            reasons.append("ad/affiliate URL path hint")
        if not reasons:
            reasons.append("external embedded iframe")
        return ClassifiedThirdPartyUrl(
            url=norm.url,
            host=host,
            registrable_domain=reg,
            category=ThirdPartyCategory.AD_LANDING_LEAD,
            source_element=source_element,
            reason=", ".join(reasons),
        )

    return ClassifiedThirdPartyUrl(
        url=norm.url,
        host=host,
        registrable_domain=reg,
        category=ThirdPartyCategory.THIRD_PARTY_OTHER,
        source_element=source_element,
        reason="external third-party reference",
    )


def analyze_passive_ads(
    parsed: ParsedPage,
    redirects: RedirectSummary | None = None,
) -> AdAnalysisReport:
    """Analisis pasif elemen iklan, iframe, script, banner, dan redirect dari hasil crawl."""
    page_reg = parsed.base_registrable_domain
    items: list[ClassifiedThirdPartyUrl] = []
    seen_keys: set[tuple[str, str]] = set()

    def _add(item: ClassifiedThirdPartyUrl | None) -> None:
        if item is None:
            return
        key = (item.url, item.source_element)
        if key not in seen_keys:
            seen_keys.add(key)
            items.append(item)

    for script in parsed.scripts:
        _add(
            classify_third_party_url(
                script.src,
                page_registrable_domain=page_reg,
                source_element="script",
            )
        )

    for frame in parsed.iframes:
        _add(
            classify_third_party_url(
                frame.src,
                page_registrable_domain=page_reg,
                source_element="iframe",
                in_ad_container=frame.in_ad_container,
                width=frame.width,
                height=frame.height,
            )
        )

    for link in parsed.links:
        if not link.is_external:
            continue
        is_banner = link.has_image_child
        elem = "banner_link" if is_banner else ("ad_link" if link.in_ad_container else "link")
        if elem == "link" and not any(h in link.url.lower() for h in _AD_PATH_HINTS):
            continue
        _add(
            classify_third_party_url(
                link.url,
                page_registrable_domain=page_reg,
                source_element=elem,
                in_ad_container=link.in_ad_container,
                is_clickable_banner=is_banner,
                width=link.image_width,
                height=link.image_height,
            )
        )

    if redirects is not None and redirects.crossed_registrable_domain:
        for hop in redirects.hops:
            _add(
                classify_third_party_url(
                    hop.location,
                    page_registrable_domain=page_reg,
                    source_element="redirect",
                )
            )
        if redirects.meta_refresh_url:
            _add(
                classify_third_party_url(
                    redirects.meta_refresh_url,
                    page_registrable_domain=page_reg,
                    source_element="redirect",
                )
            )
        for js_url in redirects.js_redirect_urls:
            _add(
                classify_third_party_url(
                    js_url,
                    page_registrable_domain=page_reg,
                    source_element="redirect",
                )
            )

    ad_nets = sorted(
        {i.registrable_domain for i in items if i.category == ThirdPartyCategory.AD_NETWORK}
    )
    analytics = sorted(
        {i.registrable_domain for i in items if i.category == ThirdPartyCategory.ANALYTICS}
    )
    cdns = sorted(
        {i.registrable_domain for i in items if i.category == ThirdPartyCategory.CDN_INFRA}
    )
    leads = list(
        dict.fromkeys(i.url for i in items if i.category == ThirdPartyCategory.AD_LANDING_LEAD)
    )

    publisher_likely = bool(ad_nets) or any(
        i.category == ThirdPartyCategory.AD_LANDING_LEAD
        and i.source_element in {"banner_link", "ad_link", "iframe"}
        for i in items
    )
    notes: list[str] = []
    if publisher_likely:
        notes.append(
            "Halaman menampilkan slot iklan/banner pihak ketiga; situs penayang belum tentu "
            "operator judol — landing page tujuan harus dianalisis terpisah."
        )

    return AdAnalysisReport(
        page_url=parsed.base_url,
        page_registrable_domain=page_reg,
        items=items,
        ad_network_domains=ad_nets,
        analytics_domains=analytics,
        cdn_domains=cdns,
        landing_leads=leads,
        publisher_likely=publisher_likely,
        notes=notes,
    )
