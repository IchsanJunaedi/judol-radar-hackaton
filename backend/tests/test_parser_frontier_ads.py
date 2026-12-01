"""Unit test Tahap 3B: HTML parser, redirect tracker, frontier, dan ad intelligence pasif."""

from app.ads.analyzer import ThirdPartyCategory, analyze_passive_ads
from app.crawler.frontier import CrawlFrontier
from app.crawler.parser import parse_html
from app.crawler.redirect import analyze_redirects
from app.crawler.safe_fetch import RedirectHop

SAMPLE_PUBLISHER_HTML = """<!doctype html>
<html>
<head>
  <title>  Berita Lokal Hari Ini  </title>
  <meta name="description" content="Portal berita dan artikel umum.">
  <meta http-equiv="refresh" content="5; url=https://rotator.example.org/go">
  <link rel="canonical" href="https://berita.example.id/artikel-1">
  <script src="https://www.googletagmanager.com/gtag/js?id=G-123"></script>
  <script src="https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js"></script>
  <script src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js"></script>
  <script>
    if (false) { window.location.href = "https://landing-js.example.net/promo"; }
  </script>
</head>
<body>
  <article>
    <h1>Artikel Edukasi Keamanan Siber</h1>
    <p>Membahas bahaya iklan pop-up berbahaya di internet.</p>
    <a href="/tentang">Tentang Kami</a>
    <a href="javascript:void(0)">Ignore JS</a>
  </article>

  <div class="sidebar-banner-slot">
    <a href="https://slot-landing.example.xyz/daftar?aff_id=99" rel="nofollow sponsored">
      <img src="https://cdn.berita.example.id/b.png" alt="Bonus Slot" width="300" height="250" />
    </a>
    <iframe
      src="https://ad-frame.example.org/slot"
      width="728"
      height="90"
      sandbox="allow-scripts"
    ></iframe>
  </div>

  <form action="/login" method="post">
    <input type="text" name="username" />
    <input type="password" name="password" />
  </form>
</body>
</html>
"""


def test_parse_html_extracts_metadata_links_iframes_scripts_forms_and_redirects():
    page = parse_html(SAMPLE_PUBLISHER_HTML, "https://berita.example.id/artikel-1")

    assert page.title == "Berita Lokal Hari Ini"
    assert page.meta_description == "Portal berita dan artikel umum."
    assert page.canonical_url == "https://berita.example.id/artikel-1"
    assert "Artikel Edukasi Keamanan Siber" in page.visible_text
    assert "window.location" not in page.visible_text  # script dibuang dari visible_text

    # Links
    assert len(page.links) == 2  # javascript:void(0) diabaikan
    internal_link = page.links[0]
    assert internal_link.url == "https://berita.example.id/tentang"
    assert internal_link.is_external is False

    banner_link = page.links[1]
    assert banner_link.url == "https://slot-landing.example.xyz/daftar?aff_id=99"
    assert banner_link.is_external is True
    assert banner_link.in_ad_container is True
    assert banner_link.has_image_child is True
    assert (banner_link.image_width, banner_link.image_height) == (300, 250)

    # Iframes
    assert len(page.iframes) == 1
    assert page.iframes[0].src == "https://ad-frame.example.org/slot"
    assert page.iframes[0].in_ad_container is True
    assert (page.iframes[0].width, page.iframes[0].height) == (728, 90)
    assert page.iframes[0].sandbox == "allow-scripts"

    # Scripts & passive redirect hints
    assert len(page.scripts) == 3
    assert page.meta_refresh_url == "https://rotator.example.org/go"
    assert page.js_redirect_urls == ["https://landing-js.example.net/promo"]

    # Forms
    assert len(page.forms) == 1
    assert page.forms[0].action == "https://berita.example.id/login"
    assert page.forms[0].method == "POST"
    assert page.forms[0].input_names == ("username", "password")


def test_redirect_tracker_detects_cross_domain_hops():
    hops = [
        RedirectHop(
            url="https://short.example.com/x",
            status_code=302,
            location="https://www.short.example.com/r",
            resolved_ip="93.184.216.34",
        ),
        RedirectHop(
            url="https://www.short.example.com/r",
            status_code=301,
            location="https://target.example.xyz/home",
            resolved_ip="93.184.216.34",
        ),
    ]
    summary = analyze_redirects(
        "https://short.example.com/x",
        "https://target.example.xyz/home",
        hops,
        meta_refresh_url="https://final.example.net/",
    )
    assert summary.hop_count == 2
    assert summary.crossed_registrable_domain is True
    assert summary.domains_visited == ("example.com", "example.xyz")
    assert summary.meta_refresh_url == "https://final.example.net/"


def test_frontier_dedup_depth_limit_binary_skip_and_host_budget():
    f = CrawlFrontier(max_depth=1, max_pages=4, max_pages_per_host=2)

    assert f.add("https://www.Example.com/page1#sec", depth=0) is True
    assert f.add("https://example.com/page1", depth=0) is False  # duplikat kanonis
    assert f.add("https://example.com/logo.png", depth=1) is False  # asset biner ditolak
    assert f.add("http://127.0.0.1/admin", depth=0) is False  # IP ditolak
    assert f.add("https://example.com/page2", depth=1) is True
    assert f.add("https://example.com/page3", depth=1) is False  # melebihi max_pages_per_host=2
    assert f.add("https://other.example.org/a", depth=2) is False  # melebihi max_depth=1
    assert f.add("https://other.example.org/a", depth=1) is True

    first = f.pop()
    assert first is not None and first.url == "https://example.com/page1" and first.depth == 0
    stats = f.stats()
    assert stats["enqueued_total"] == 3
    assert stats["skipped_duplicates"] == 1
    assert stats["skipped_depth"] == 1
    assert stats["skipped_invalid"] == 2
    assert stats["skipped_budget"] == 1


def test_passive_ad_intelligence_distinguishes_analytics_cdn_ad_networks_and_landing_leads():
    page = parse_html(SAMPLE_PUBLISHER_HTML, "https://berita.example.id/artikel-1")
    redirects = analyze_redirects(
        "https://berita.example.id/artikel-1",
        "https://berita.example.id/artikel-1",
        [],
        meta_refresh_url=page.meta_refresh_url,
        js_redirect_urls=page.js_redirect_urls,
    )
    report = analyze_passive_ads(page, redirects)

    # Analytics, CDN, dan Ad network harus terpisah rapi
    assert "googletagmanager.com" in report.analytics_domains
    assert "cloudflare.com" in report.cdn_domains
    assert "googlesyndication.com" in report.ad_network_domains

    # Landing leads eksternal (banner <a><img> & iframe iklan) ditandai terpisah dari analytics/CDN
    assert "https://slot-landing.example.xyz/daftar?aff_id=99" in report.landing_leads
    assert "https://ad-frame.example.org/slot" in report.landing_leads
    assert all("googletagmanager.com" not in lead for lead in report.landing_leads)
    assert all("cloudflare.com" not in lead for lead in report.landing_leads)

    # Situs penayang iklan ditandai publisher_likely=True dengan catatan pemisahan operator
    assert report.publisher_likely is True
    assert any("penayang" in note.lower() for note in report.notes)
    cats = {i.category for i in report.items}
    assert {
        ThirdPartyCategory.ANALYTICS,
        ThirdPartyCategory.CDN_INFRA,
        ThirdPartyCategory.AD_NETWORK,
        ThirdPartyCategory.AD_LANDING_LEAD,
    }.issubset(cats)
