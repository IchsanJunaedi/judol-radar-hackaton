"""Kolektor bukti OSINT pasif (read-only) untuk Dossier Hackathon 303.

Seluruh pengambilan bukti bersifat pasif (GET/DNS/RDAP/TLS/urlscan publik/Playwright read-only),
tanpa modifikasi DOM dan tanpa pengujian celah aktif.
"""

from __future__ import annotations

import base64
import codecs
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
import socket
import ssl
import struct
from dataclasses import dataclass, field
from datetime import timedelta, timezone, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import dns.resolver
import httpx
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

WIB = timezone(timedelta(hours=7))

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_JUDOL_KEYWORDS = [
    "slot gacor",
    "situs slot",
    "maxwin",
    "rtp",
    "deposit",
    "withdraw",
    "wd",
    "bonus",
    "pragmatic",
    "pg soft",
    "habanero",
    "togel",
    "kasino",
    "casino",
    "livechat",
    "daftar",
    "login",
    "link alternatif",
]

_LEGAL_PATTERNS: list[tuple[str, str]] = [
    ("PAGCOR", r"pagcor"),
    ("UK Gambling Commission", r"gamblingcommission\.gov\.uk|ukgc"),
    ("Malta Gaming Authority (MGA)", r"mga\.org\.mt|malta gaming"),
    ("Curacao eGaming", r"curacao|gaming-curacao"),
    ("iTechLabs", r"itechlabs"),
    ("Gaming Labs (GLI)", r"gaminglabs"),
    ("BMM Testlabs", r"bmm\.com|bmm testlabs"),
    ("Badge 18+", r"\b18\+\b"),
]

_BANK_RE = re.compile(
    r"\b(BCA|BRI|BNI|MANDIRI|CIMB|BSI|PERMATA|DANAMON|SEABANK)\b[^0-9]{0,20}(\d[\d\s-]{8,18}\d)",
    re.IGNORECASE,
)
_EWALLET_RE = re.compile(
    r"\b(DANA|OVO|GOPAY|SHOPEEPAY|LINKAJA)\b[^0-9]{0,20}(08[\d\s-]{8,13}\d)",
    re.IGNORECASE,
)
_NMID_RE = re.compile(r"\b(ID\d{12,18})\b")
_VA_RE = re.compile(
    r"\b(?:VA|virtual\s+account)[:\s]*([0-9]{10,20})\b",
    re.IGNORECASE,
)
_LINK_ALT_PATHS = (
    "/page/link-alternatif",
    "/page/link-alternatif/",
    "/link-alternatif",
    "/link-alternatif/",
    "/alternatif",
    "/alternatif/",
    "/links",
    "/mirror",
    "/rtp",
)

# Host platform umum yang bukan mirror brand (livechat, app store, CDN, sosmed).
_MIRROR_BLOCKLIST = {
    "livechat.com",
    "livechatinc.com",
    "cdn.livechatinc.com",
    "play.google.com",
    "google.com",
    "cdnjs.cloudflare.com",
    "t.me",
    "wa.me",
    "whatsapp.com",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "youtube.com",
    "twitter.com",
    "x.com",
    "bit.ly",
    "googletagmanager.com",
    "google-analytics.com",
    "gstatic.com",
    "fonts.googleapis.com",
    "animare.org",
    "gyazo.com",
    "i.gyazo.com",
    "schema.org",
    "w3.org",
    "ogp.me",
    "gmpg.org",
    "googleapis.com",
    "fontawesome.com",
    "jsdelivr.net",
    "unpkg.com",
    "openai.com",
    "bzrcdn.openai.com",
    "facebook.net",
    "connect.facebook.net",
}

# Domain shortener / link-hub: kuat sebagai bukti "link alternatif".
_LINK_HUB_HOSTS = {
    "dub.sh",
    "heylink.me",
    "rebrand.ly",
    "tinyurl.com",
    "bit.ly",
    "cutt.ly",
    "s.id",
    "sundul.in",
    "idn.bio",
    "bio.site",
    "linktr.ee",
    "taplink.cc",
    "lynk.id",
    "link.click",
    "zymotr.com",
}

_ASSET_EXT_RE = re.compile(
    r"\.(?:jpe?g|png|gif|webp|svg|bmp|ico|js|css|woff2?|ttf|eot|mp4|webm|mp3|pdf)(?:[?#]|$)",
    re.I,
)
_ASSET_PATH_RE = re.compile(r"/(?:img|image[s]?|img-ms|asset[s]?|static|build|media|banner|template|sdk|dist)/", re.I)
_TLD_RE = re.compile(r"^[a-z]{2,24}$")
_JS_LABELS = {
    "screen",
    "window",
    "document",
    "navigator",
    "location",
    "console",
    "math",
    "json",
    "object",
    "array",
    "string",
    "number",
    "this",
    "self",
    "arguments",
    "constructor",
    "prototype",
}


def _looks_like_asset(url: str) -> bool:
    path = urlparse(url if "://" in url else "https://" + url).path or ""
    return bool(_ASSET_EXT_RE.search(path) or _ASSET_PATH_RE.search(path))


def _host_of(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    try:
        host = (urlparse(value).hostname or "").lower().removeprefix("www.")
    except Exception:  # noqa: BLE001
        return ""
    if not host or "." not in host:
        return ""
    labels = host.split(".")
    if labels[0] in _JS_LABELS:
        return ""
    tld = labels[-1]
    if not (tld.startswith("xn--") or _TLD_RE.match(tld)):
        return ""
    return host


def _is_link_hub(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in _LINK_HUB_HOSTS)


_URL_RE = re.compile(r"https?://[^\s\"'<>|,]+", re.I)
_BARE_DOMAIN_RE = re.compile(r"\b((?:[a-z0-9-]+\.)+[a-z]{2,}/[^\s\"'<>|,]*)", re.I)


def _brand_stem(seed: str) -> str:
    stem = seed.split(".")[0].lower()
    m = re.match(r"^([a-z]{4,})", stem)
    return m.group(1) if m else ""


def _link_alt_candidates(html: str, final_url: str, seed: str) -> tuple[str, list[dict]]:
    """Kumpulkan mirror/host alternatif dari teks/widget LINK ALTERNATIF + redirect.

    Hanya host yang benar-benar dipromosikan situs sendiri yang diambil; host
    platform umum (livechat, Play Store, CDN) dibuang agar bukti LINK_ALT kuat.
    """
    seed_host = _host_of(seed)
    entries: dict[str, dict] = {}

    def add(raw: str, source: str) -> None:
        raw = (raw or "").strip()
        host = _host_of(raw)
        if not host or host == seed_host:
            return
        if host in _MIRROR_BLOCKLIST or host in entries:
            return
        if _looks_like_asset(raw):
            return
        entries[host] = {"host": host, "url": raw[:180], "source": source}

    contexts = ""
    for m in re.finditer(r"link\s*alternatif", html, re.I):
        contexts += html[max(0, m.start() - 60) : m.start() + 420] + " "
    plain = re.sub(r"<[^>]+>", " ", contexts)
    for m in _URL_RE.finditer(plain):
        add(m.group(0), "teks/tombol LINK ALTERNATIF")
    for m in _BARE_DOMAIN_RE.finditer(plain):
        add(m.group(1), "teks/tombol LINK ALTERNATIF")

    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        classes = " ".join(a.get("class") or [])
        hay = f"{classes} {a.get_text(' ', strip=True)}".lower()
        if "alternatif" in hay or "mirror" in hay:
            add(a["href"], "anchor LINK ALTERNATIF")

    final_host = _host_of(final_url)
    stem = _brand_stem(seed)
    if final_host and final_host != seed_host and final_host not in _MIRROR_BLOCKLIST:
        compact = final_host.replace("-", "").replace(".", "")
        if not stem or stem in compact:
            add(f"https://{final_host}", "redirect otomatis ke domain alternatif")

    if re.search(r"link\s*alternatif", html, re.I) and stem:
        for a in soup.find_all("a", href=True):
            host = _host_of(a["href"])
            if host and stem in host.replace("-", "").replace(".", ""):
                add(a["href"], "host satu brand di widget link alternatif")

    return str(final_url or ""), list(entries.values())[:20]



def mmh3_32_signed(data: bytes, seed: int = 0) -> int:
    """MurmurHash3 32-bit signed (kompatibel penuh dengan favicon hash Shodan)."""
    c1 = 0xCC9E2D51
    c2 = 0x1B873593
    length = len(data)
    h1 = seed & 0xFFFFFFFF
    nblocks = length // 4

    for i in range(nblocks):
        k1 = struct.unpack_from("<I", data, i * 4)[0]
        k1 = (k1 * c1) & 0xFFFFFFFF
        k1 = ((k1 << 15) | (k1 >> 17)) & 0xFFFFFFFF
        k1 = (k1 * c2) & 0xFFFFFFFF
        h1 ^= k1
        h1 = ((h1 << 13) | (h1 >> 19)) & 0xFFFFFFFF
        h1 = (h1 * 5 + 0xE6546B64) & 0xFFFFFFFF

    tail_index = nblocks * 4
    k1 = 0
    tail_size = length & 3
    if tail_size >= 3:
        k1 ^= data[tail_index + 2] << 16
    if tail_size >= 2:
        k1 ^= data[tail_index + 1] << 8
    if tail_size >= 1:
        k1 ^= data[tail_index]
        k1 = (k1 * c1) & 0xFFFFFFFF
        k1 = ((k1 << 15) | (k1 >> 17)) & 0xFFFFFFFF
        k1 = (k1 * c2) & 0xFFFFFFFF
        h1 ^= k1

    h1 ^= length
    h1 ^= h1 >> 16
    h1 = (h1 * 0x85EBCA6B) & 0xFFFFFFFF
    h1 ^= h1 >> 13
    h1 = (h1 * 0xC2B2AE35) & 0xFFFFFFFF
    h1 ^= h1 >> 16
    return h1 - 0x100000000 if h1 & 0x80000000 else h1


def compute_favicon_mmh3(favicon_bytes: bytes) -> int:
    b64 = codecs.encode(favicon_bytes, "base64")
    return mmh3_32_signed(b64)


def normalize_seed_domain(raw: str) -> str:
    s = raw.strip().lower()
    if "://" in s:
        s = urlparse(s).hostname or s
    s = s.split("/")[0].split(":")[0].strip(".")
    if s.startswith("www."):
        s = s[4:]
    return s


@dataclass
class PeerSignal:
    domain: str
    http_status: int = 0
    favicon_mmh3: int | None = None
    trackers: list[str] = field(default_factory=list)
    tls_san: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)
    rdap_created: str = "-"
    rdap_registrar: str = "-"
    shared_signal_classes: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class ScreenshotEvidence:
    label: str
    url: str
    captured_at_human: str
    file_path: str
    b64_png: str
    sha256: str = ""


@dataclass
class DossierEvidence:
    seed_domain: str
    url: str
    collected_at_iso: str
    collected_at_human: str
    http_status: int = 0
    final_url: str = ""
    redirect_chain: list[dict] = field(default_factory=list)
    headers: dict[str, str] = field(default_factory=dict)
    title: str = ""
    text_excerpt: str = ""
    keywords_found: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)
    nameservers: list[str] = field(default_factory=list)
    rdap_registrar: str = "-"
    rdap_created: str = "-"
    rdap_updated: str = "-"
    rdap_abuse_email: str = "-"
    rdap_status: list[str] = field(default_factory=list)
    tls_issuer: str = "-"
    tls_not_before: str = "-"
    tls_not_after: str = "-"
    tls_san: list[str] = field(default_factory=list)
    favicon_url: str = ""
    favicon_mmh3: int | None = None
    ga_ids: list[str] = field(default_factory=list)
    gtm_ids: list[str] = field(default_factory=list)
    adsense_ids: list[str] = field(default_factory=list)
    pixel_ids: list[str] = field(default_factory=list)
    ad_pixel_ids: list[str] = field(default_factory=list)
    livechat_ids: list[str] = field(default_factory=list)
    affiliate_links: list[str] = field(default_factory=list)
    mirror_links: list[str] = field(default_factory=list)
    link_alt_url: str = ""
    link_alt_mirrors: list[str] = field(default_factory=list)
    link_alt_sources: list[dict] = field(default_factory=list)
    ads_redirect_chains: list[list[str]] = field(default_factory=list)
    legal_claims: list[dict] = field(default_factory=list)
    urlscan_permalink: str = ""
    payment_findings: list[dict] = field(default_factory=list)
    payment_map: dict | None = None
    store_listings: list[dict] = field(default_factory=list)
    legal_inconsistencies: list[dict] = field(default_factory=list)
    deposit_url: str = ""
    deposit_text_excerpt: str = ""
    passive_paths: dict[str, dict] = field(default_factory=dict)
    peers: list[PeerSignal] = field(default_factory=list)
    screenshots: list[ScreenshotEvidence] = field(default_factory=list)


def _fetch_dns(domain: str) -> tuple[list[str], list[str]]:
    ips: list[str] = []
    nss: list[str] = []
    resolver = dns.resolver.Resolver()
    resolver.lifetime = 6.0
    try:
        ips = sorted({str(r) for r in resolver.resolve(domain, "A")})
    except Exception:
        try:
            ips = sorted({info[4][0] for info in socket.getaddrinfo(domain, 443, socket.AF_INET)})
        except Exception:
            ips = []
    try:
        nss = sorted({str(r).rstrip(".").lower() for r in resolver.resolve(domain, "NS")})
    except Exception:
        nss = []
    return ips, nss


def _fetch_tls(domain: str) -> tuple[str, str, str, list[str]]:
    try:
        ctx = ssl.create_default_context()
        with ctx.wrap_socket(socket.socket(), server_hostname=domain) as s:
            s.settimeout(8.0)
            s.connect((domain, 443))
            cert = s.getpeercert()
        issuer_dict = dict(x[0] for x in cert.get("issuer", []))
        issuer = issuer_dict.get("organizationName") or issuer_dict.get("commonName") or "-"
        sans = [v for k, v in cert.get("subjectAltName", []) if k == "DNS"][:25]
        return issuer, str(cert.get("notBefore") or "-"), str(cert.get("notAfter") or "-"), sans
    except Exception:
        return "-", "-", "-", []


def _fetch_rdap(domain: str, client: httpx.Client) -> dict:
    out = {
        "registrar": "-",
        "created": "-",
        "updated": "-",
        "abuse_email": "-",
        "nameservers": [],
        "status": [],
    }
    urls: list[str] = []
    if domain.endswith(".com"):
        urls.append(f"https://rdap.verisign.com/com/v1/domain/{domain}")
    elif domain.endswith(".net"):
        urls.append(f"https://rdap.verisign.com/net/v1/domain/{domain}")
    urls.append(f"https://rdap.org/domain/{domain}")

    j = None
    for rdap_url in urls:
        try:
            resp = client.get(rdap_url, follow_redirects=True, timeout=10.0)
            if resp.status_code == 200:
                j = resp.json()
                break
        except Exception:
            continue
    if not j:
        return out
    try:
        events = {ev.get("eventAction"): ev.get("eventDate") for ev in j.get("events", [])}
        out["created"] = events.get("registration") or "-"
        out["updated"] = events.get("last changed") or "-"
        out["status"] = j.get("status") or []
        out["nameservers"] = sorted(
            {ns.get("ldhName", "").rstrip(".").lower() for ns in j.get("nameservers", []) if ns.get("ldhName")}
        )
        for ent in j.get("entities", []):
            roles = ent.get("roles") or []
            if "registrar" in roles:
                for item in (ent.get("vcardArray") or [None, []])[1]:
                    if item[0] == "fn":
                        out["registrar"] = str(item[3])
                for sub in ent.get("entities") or []:
                    if "abuse" in (sub.get("roles") or []):
                        for item in (sub.get("vcardArray") or [None, []])[1]:
                            if item[0] == "email":
                                out["abuse_email"] = str(item[3])
    except Exception:
        pass
    return out


def _fetch_favicon_hash(base_url: str, soup: BeautifulSoup, client: httpx.Client) -> tuple[str, int | None]:
    candidates: list[str] = []
    for link in soup.find_all("link", href=True):
        rel = " ".join(link.get("rel") or []).lower()
        if "icon" in rel:
            candidates.append(urljoin(base_url, link["href"].strip()))
    candidates.append(urljoin(base_url, "/favicon.ico"))

    for fav_url in candidates[:3]:
        try:
            r = client.get(fav_url, follow_redirects=True, timeout=8.0)
            if r.status_code == 200 and 16 <= len(r.content) <= 500_000:
                ctype = (r.headers.get("content-type") or "").lower()
                if "html" not in ctype:
                    return fav_url, compute_favicon_mmh3(r.content)
        except Exception:
            continue
    return "", None


def _extract_trackers(html: str) -> dict[str, list[str]]:
    tiktok = sorted(
        set(re.findall(r"ttq\.load\(\s*['\"]([A-Z0-9]{8,24})['\"]", html))
    )
    google_ads = sorted(set(re.findall(r"\bAW-\d{9,12}\b", html)))
    twitter = sorted(
        set(re.findall(r"twq\(\s*['\"]init['\"]\s*,\s*['\"]([a-z0-9]{4,12})['\"]", html, re.I))
    )
    bing = ["uetq"] if re.search(r"\buetq\b", html) else []
    ad_pixel = [f"tiktok:{x}" for x in tiktok] + google_ads + [
        f"x:{x}" for x in twitter
    ] + bing
    return {
        "ga": sorted(set(re.findall(r"\bG-[A-Z0-9]{6,14}\b", html))),
        "gtm": sorted(set(re.findall(r"\bGTM-[A-Z0-9]{5,12}\b", html))),
        "adsense": sorted(set(re.findall(r"\bca-pub-\d{10,20}\b", html))),
        "pixel": sorted(
            set(re.findall(r"fbq\(\s*['\"]init['\"]\s*,\s*['\"](\d{10,20})['\"]", html))
        ),
        "ad_pixel": sorted(set(ad_pixel)),
        "livechat": sorted(set(re.findall(r"livechat\.com/chat-with/(\d+)", html))),
    }


def _fetch_urlscan_permalink(domain: str, client: httpx.Client) -> str:
    try:
        r = client.get(
            "https://urlscan.io/api/v1/search/",
            params={"q": f"domain:{domain}", "size": "1"},
            timeout=8.0,
        )
        if r.status_code == 200:
            results = r.json().get("results") or []
            if results:
                raw_res = str(results[0].get("result") or "")
                # Ubah API URL https://urlscan.io/api/v1/result/<id>/ -> permalink publik https://urlscan.io/result/<id>/
                return raw_res.replace("/api/v1/result/", "/result/")
    except Exception:
        pass
    return ""


def _inspect_peer(
    peer_domain: str,
    seed_ev: DossierEvidence,
    client: httpx.Client,
) -> PeerSignal:
    peer = PeerSignal(domain=peer_domain)
    peer_ips, _ = _fetch_dns(peer_domain)
    peer.ips = peer_ips
    _, _, _, peer_sans = _fetch_tls(peer_domain)
    peer.tls_san = peer_sans
    p_rdap = _fetch_rdap(peer_domain, client)
    peer.rdap_created = p_rdap["created"]
    peer.rdap_registrar = p_rdap["registrar"]

    try:
        r = client.get(f"https://{peer_domain}/", follow_redirects=True, timeout=10.0)
        peer.http_status = r.status_code
        soup = BeautifulSoup(r.text, "html.parser")
        _, fav_hash = _fetch_favicon_hash(str(r.url), soup, client)
        peer.favicon_mmh3 = fav_hash
        tr = _extract_trackers(r.text)
        peer.trackers = (
            tr["ga"] + tr["gtm"] + tr["adsense"] + tr["pixel"] + tr["ad_pixel"] + tr["livechat"]
        )
    except Exception as exc:
        peer.note = f"fetch err: {type(exc).__name__}"

    seed_trackers = set(
        seed_ev.ga_ids
        + seed_ev.gtm_ids
        + seed_ev.adsense_ids
        + seed_ev.pixel_ids
        + seed_ev.ad_pixel_ids
        + seed_ev.livechat_ids
    )
    classes: list[str] = []
    if seed_ev.favicon_mmh3 is not None and peer.favicon_mmh3 == seed_ev.favicon_mmh3:
        classes.append("konten(favicon)")
    if seed_trackers and (seed_trackers & set(peer.trackers)):
        classes.append("pelacak(tracker_id)")
    if seed_ev.tls_san and (set(seed_ev.tls_san) & set(peer.tls_san)):
        classes.append("sertifikat(SAN)")
    if seed_ev.ips and (set(seed_ev.ips) & set(peer.ips)):
        classes.append("infra(IP)")
    peer.shared_signal_classes = classes
    return peer


_PAY_INFO_PATHS = (
    "/page/bank-schedule",
    "/page/jadwal-bank",
    "/jadwal-bank",
    "/page/deposit",
    "/page/cara-deposit",
    "/page/metode-deposit",
    "/cara-deposit",
    "/deposit",
)

_PAY_TEXT_HINT = re.compile(
    r"(jadwal\s*bank|min(?:imal)?\s*(?:deposit|depo)|e-?money|q-?ris|24\s*jam)", re.I
)


def _text_of(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ", strip=True))


def _probe_payment_info_pages(
    base_url: str, seed: str, client: httpx.Client, home_html: str
) -> tuple[str, str]:
    """Cari halaman statis yang memuat peta pembayaran (jadwal bank, cara deposit)."""
    seed_host = _host_of(seed)
    candidates: list[str] = [urljoin(base_url, p) for p in _PAY_INFO_PATHS]
    home_soup = BeautifulSoup(home_html, "html.parser")
    for a in home_soup.find_all("a", href=True):
        label = a.get_text(" ", strip=True).lower()
        if any(k in label for k in ("jadwal bank", "cara deposit", "metode deposit", "bank schedule")):
            candidates.append(urljoin(base_url, a["href"]))

    best_url, best_text, best_score = "", "", 0
    seen: set[str] = set()
    for url in candidates:
        if url in seen or _host_of(url) != seed_host:
            continue
        seen.add(url)
        try:
            r = client.get(url, follow_redirects=True, timeout=12.0)
        except Exception:
            continue
        if r.status_code != 200 or len(r.text) < 800:
            continue
        text = _text_of(r.text)
        if not _PAY_TEXT_HINT.search(text):
            continue
        score = len(_PAY_TEXT_HINT.findall(text))
        if score > best_score:
            best_url, best_text, best_score = str(r.url), text[:4000], score
    return best_url, best_text


def _probe_link_alt_pages(
    base_url: str, seed: str, client: httpx.Client
) -> tuple[str, list[dict]]:
    """Cari halaman link alternatif dan kumpulkan host mirror eksternal."""
    best_url = ""
    entries: dict[str, dict] = {}
    seed_host = _host_of(seed)

    def add(raw: str, source: str) -> None:
        raw = (raw or "").strip()
        host = _host_of(raw)
        if not host or host == seed_host:
            return
        if host in _MIRROR_BLOCKLIST or host in entries:
            return
        if _looks_like_asset(raw):
            return
        entries[host] = {"host": host, "url": raw[:180], "source": source}

    for path in _LINK_ALT_PATHS:
        try:
            r = client.get(urljoin(base_url, path), follow_redirects=True, timeout=10.0)
            if r.status_code != 200 or len(r.text) < 300:
                continue
            page_src = f"halaman {urljoin(base_url, path)}"
            stem = _brand_stem(seed)
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                label = a.get_text(" ", strip=True).lower()
                if not href.startswith("http"):
                    continue
                host = _host_of(href)
                rootish = urlparse(href).path in ("", "/")
                promotional = any(
                    k in f"{label} {href.lower()}"
                    for k in ("alternatif", "mirror", "daftar", "login", "rtp", "gacor")
                )
                brand = bool(stem) and stem in host.replace("-", "").replace(".", "")
                if not (rootish or promotional or brand or _is_link_hub(host)):
                    continue
                src = page_src
                if promotional or "alternatif" in label:
                    src = f"anchor '{a.get_text(' ', strip=True)[:24]}' di {page_src}"
                add(href, src)
            plain = re.sub(r"<[^>]+>", " ", r.text)
            plain = re.sub(r"\s+", " ", plain)
            for m in _URL_RE.finditer(plain):
                raw = m.group(0)
                host = _host_of(raw)
                if (
                    _is_link_hub(host)
                    or (bool(stem) and stem in host.replace("-", "").replace(".", ""))
                    or urlparse(raw).path in ("", "/")
                ):
                    add(raw, page_src)
            for m in _BARE_DOMAIN_RE.finditer(plain):
                raw = "https://" + m.group(1)
                host = _host_of(raw)
                if _is_link_hub(host) or (bool(stem) and stem in host.replace("-", "").replace(".", "")):
                    add(raw, page_src)
            if len(entries) >= 2 or "alternatif" in path:
                if not best_url:
                    best_url = str(r.url)
                if len(entries) >= 6:
                    break
        except Exception:
            continue
    return best_url, list(entries.values())[:20]


def _trace_redirect_chain(client: httpx.Client, start_url: str, *, max_hops: int = 5) -> list[str]:
    chain = [start_url]
    url = start_url
    for _ in range(max_hops - 1):
        try:
            r = client.get(url, follow_redirects=False, timeout=10.0)
            if r.status_code not in (301, 302, 303, 307, 308):
                break
            loc = r.headers.get("location") or ""
            if not loc:
                break
            url = urljoin(url, loc)
            if url in chain:
                break
            chain.append(url)
        except Exception:
            break
    return chain


def _dedupe_payment_findings(items: list[dict]) -> list[dict]:
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for pf in items:
        key = (str(pf.get("method", "")), str(pf.get("detail", ""))[:120])
        if key in seen:
            continue
        seen.add(key)
        out.append(pf)
    return out


def collect_dossier_evidence(
    seed_domain_raw: str,
    *,
    peer_domains: list[str] | None = None,
    screenshot_out_dir: Path | None = None,
    capture_screenshots: bool = True,
) -> DossierEvidence:
    """Kumpulkan seluruh bukti OSINT pasif & screenshot Playwright untuk 1 seed_domain."""
    seed = normalize_seed_domain(seed_domain_raw)
    url = f"https://{seed}/"
    now = datetime.now(WIB)
    ev = DossierEvidence(
        seed_domain=seed,
        url=url,
        collected_at_iso=now.isoformat(timespec="seconds"),
        collected_at_human=now.strftime("%d %b %Y %H:%M:%S WIB"),
    )

    with httpx.Client(headers={"User-Agent": _UA}, timeout=15.0) as client:
        # 1. HTTP GET utama
        r = client.get(url, follow_redirects=True)
        ev.http_status = r.status_code
        ev.final_url = str(r.url)
        ev.headers = dict(r.headers)
        ev.redirect_chain = [
            {"status": h.status_code, "url": str(h.url), "location": h.headers.get("location", "")}
            for h in r.history
        ]

        soup = BeautifulSoup(r.text, "html.parser")
        ev.title = (soup.title.get_text(" ", strip=True) if soup.title else "")[:220]
        full_text = soup.get_text(" ", strip=True)
        ev.text_excerpt = full_text[:1500]
        low_text = full_text.lower()
        ev.keywords_found = [kw for kw in _JUDOL_KEYWORDS if kw in low_text]

        # 2. Trackers, Affiliate, Mirrors, Legal Claims
        tr = _extract_trackers(r.text)
        ev.ga_ids = tr["ga"]
        ev.gtm_ids = tr["gtm"]
        ev.adsense_ids = tr["adsense"]
        ev.pixel_ids = tr["pixel"]
        ev.ad_pixel_ids = tr["ad_pixel"]
        ev.livechat_ids = tr["livechat"]

        aff_set: set[str] = set()
        mir_set: set[str] = set()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href.startswith("http"):
                continue
            host = (urlparse(href).hostname or "").lower().removeprefix("www.")
            if not host or host == seed:
                continue
            txt = (a.get_text(" ", strip=True) + " " + href).lower()
            if any(k in txt for k in ("alternatif", "mirror", "rtp", "cari", "login", "daftar")):
                mir_set.add(href[:180])
            if any(k in href.lower() for k in ("ref=", "clickid=", "utm_", "moveurls", "short", "bit.ly")):
                aff_set.add(href[:180])
        ev.affiliate_links = sorted(aff_set)[:12]
        ev.mirror_links = sorted(mir_set)[:12]

        ev.link_alt_url, alt_entries = _link_alt_candidates(r.text, str(ev.final_url), seed)
        probe_url, probe_entries = _probe_link_alt_pages(ev.final_url, seed, client)
        if probe_url and probe_entries:
            ev.link_alt_url = probe_url
        known = {e["host"] for e in alt_entries}
        for entry in probe_entries:
            host = entry["host"]
            if host in known or host in _MIRROR_BLOCKLIST:
                continue
            alt_entries.append(entry)
            known.add(host)
        ev.link_alt_mirrors = [e["host"] for e in alt_entries][:20]
        ev.link_alt_sources = alt_entries[:20]
        if not ev.link_alt_url and ev.link_alt_mirrors:
            ev.link_alt_url = str(ev.final_url)

        # 3. Peta pembayaran statis (jadwal bank / cara deposit) — tanpa login.
        pay_url, pay_text = _probe_payment_info_pages(ev.final_url, seed, client, r.text)
        if pay_text:
            ev.deposit_url = pay_url
            ev.deposit_text_excerpt = pay_text

        for aff in ev.affiliate_links[:4]:
            chain = _trace_redirect_chain(client, aff, max_hops=5)
            if len(chain) >= 2:
                ev.ads_redirect_chains.append(chain)

        for label, pat in _LEGAL_PATTERNS:
            if re.search(pat, r.text, re.IGNORECASE):
                ev.legal_claims.append({"label": label, "note": "Tercantum di HTML utama tanpa nomor lisensi terverifikasi"})

        # 3. Favicon mmh3
        ev.favicon_url, ev.favicon_mmh3 = _fetch_favicon_hash(ev.final_url, soup, client)

        # 4. DNS, RDAP, TLS, urlscan.io
        ev.ips, ev.nameservers = _fetch_dns(seed)
        rdap = _fetch_rdap(seed, client)
        ev.rdap_registrar = rdap["registrar"]
        ev.rdap_created = rdap["created"]
        ev.rdap_updated = rdap["updated"]
        ev.rdap_abuse_email = rdap["abuse_email"]
        ev.rdap_status = rdap["status"]
        if not ev.nameservers and rdap["nameservers"]:
            ev.nameservers = rdap["nameservers"]
        ev.tls_issuer, ev.tls_not_before, ev.tls_not_after, ev.tls_san = _fetch_tls(seed)
        ev.urlscan_permalink = _fetch_urlscan_permalink(seed, client)

        # 5. Passive paths & public /deposit check
        for p in ("/robots.txt", "/sitemap.xml"):
            try:
                pr = client.get(urljoin(ev.final_url, p), follow_redirects=True, timeout=8.0)
                ev.passive_paths[p] = {"status": pr.status_code, "len": len(pr.content)}
            except Exception as exc:
                ev.passive_paths[p] = {"status": 0, "error": type(exc).__name__}

        for dep_path in ("/deposit", "/banking", "/transaksi"):
            try:
                dr = client.get(urljoin(ev.final_url, dep_path), follow_redirects=True, timeout=8.0)
                if dr.status_code == 200 and len(dr.text) > 500:
                    dsoup = BeautifulSoup(dr.text, "html.parser")
                    dtext = dsoup.get_text(" ", strip=True)
                    banks = _BANK_RE.findall(dtext)
                    ewallets = _EWALLET_RE.findall(dtext)
                    nmids = _NMID_RE.findall(dtext)
                    if banks or ewallets or nmids:
                        ev.deposit_url = str(dr.url)
                        ev.deposit_text_excerpt = dtext[:1200]
                        for b, num in banks[:6]:
                            ev.payment_findings.append({"method": "Bank", "detail": f"{b.upper()} {num.strip()}"})
                        for ew, num in ewallets[:6]:
                            ev.payment_findings.append({"method": "E-wallet", "detail": f"{ew.upper()} {num.strip()}"})
                        for nmid in nmids[:4]:
                            ev.payment_findings.append({"method": "QRIS", "detail": f"NMID {nmid}"})
                        for va_m in _VA_RE.findall(dtext):
                            prefix = va_m[:5] if len(va_m) >= 5 else va_m
                            ev.payment_findings.append(
                                {"method": "VA", "detail": f"VA {va_m} (prefix {prefix})"}
                            )
                        ev.payment_findings = _dedupe_payment_findings(ev.payment_findings)
                        break
            except Exception:
                continue

        from app.submission.evidence_enrichment import enrich_dossier_evidence

        enrich_dossier_evidence(ev, homepage_html=r.text)

        # 6. Peer cluster verification (maks 12 peer secara paralel agar KLASTER_10 terverifikasi)
        unique_peers: list[str] = []
        for p in (peer_domains or []):
            norm_p = normalize_seed_domain(p)
            if norm_p and norm_p != seed and norm_p not in unique_peers:
                unique_peers.append(norm_p)
        target_peers = unique_peers[:40]
        if target_peers:
            def _run_peer(dom: str) -> PeerSignal:
                with httpx.Client(headers={"User-Agent": _UA}, timeout=12.0) as pclient:
                    return _inspect_peer(dom, ev, pclient)

            with ThreadPoolExecutor(max_workers=8) as ex:
                inspected = list(ex.map(_run_peer, target_peers))
            # Hanya masukkan peer yang benar-benar aktif (HTTP 200/301/302, tidak diblokir) & punya sinyal bersama
            ev.peers = [
                p for p in inspected
                if p.http_status in (200, 301, 302) and p.shared_signal_classes
            ]

    # 7. Playwright multi-screenshot (read-only, tanpa ubah DOM)
    if capture_screenshots:
        out_dir = screenshot_out_dir or Path("/tmp")
        out_dir.mkdir(parents=True, exist_ok=True)
        targets = [("Screenshot 01 — Halaman Utama", ev.final_url or ev.url, "shot_01_main.png")]
        if ev.link_alt_url:
            targets.append(
                (
                    "Screenshot — Halaman Link Alternatif",
                    ev.link_alt_url,
                    "shot_link_alt.png",
                )
            )
        if ev.deposit_url:
            targets.append(("Screenshot 02 — Halaman Deposit Publik", ev.deposit_url, "shot_02_deposit.png"))
        elif ev.peers:
            active_peer = next((p for p in ev.peers if p.http_status == 200), None)
            if active_peer:
                targets.append(
                    (f"Screenshot 02 — Domain Klaster ({active_peer.domain})", f"https://{active_peer.domain}/", "shot_02_cluster.png")
                )

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                for label, t_url, fname in targets:
                    page = browser.new_page(viewport={"width": 1280, "height": 800})
                    try:
                        page.goto(t_url, wait_until="domcontentloaded", timeout=25000)
                        page.wait_for_timeout(2500)
                        shot_path = out_dir / fname
                        png_bytes = page.screenshot(path=str(shot_path), full_page=False)
                        cap_time = datetime.now(WIB).strftime("%d %b %Y %H:%M:%S WIB")
                        ev.screenshots.append(
                            ScreenshotEvidence(
                                label=label,
                                url=page.url,
                                captured_at_human=cap_time,
                                file_path=str(shot_path),
                                b64_png=base64.b64encode(png_bytes).decode("ascii"),
                                sha256=hashlib.sha256(png_bytes).hexdigest(),
                            )
                        )
                    except Exception:
                        pass
                    finally:
                        page.close()
            finally:
                browser.close()

    return ev
