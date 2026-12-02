"""Filter noise hasil discovery sebelum masuk intake.

Sumber search/threat-intel mengembalikan banyak halaman yang BUKAN kandidat operator judol:
situs vendor game resmi, berita, portal regulasi, ensiklopedia, platform sosial, dan domain
institusi pemerintah/akademik. Tanpa filter ini, antrean review dan metrik source-yield
tercemar (audit P0 #6).

Aturan domain: filer ini hanya menyaring "bukan operator", tidak pernah menyimpulkan status
judol. Penolakan dicatat sebagai catatan provenance agar dapat diaudit.
"""

import re
from dataclasses import dataclass

from app.core.normalize import InvalidTarget, normalize

# Vendor game/providers resmi — bukan operator judol, dan hanya akan menjadi false positive.
_VENDOR_DOMAINS: frozenset[str] = frozenset(
    {
        "pragmaticplay.com",
        "pragmaticplay.net",
        "ppgames.net",
        "pgsoft.com",
        "pgsoft-games.com",
        "pgr-games.com",
        "habanerosystems.com",
        "playtech.com",
        "virtuefusion.com",
        "microgaming.co.uk",
        "mgsops.net",
        "gameassists.co.uk",
    }
)

# Ensiklopedia, platform sosial/hosting publik, dan portal berita umum.
_PLATFORM_AND_REFERENCE_DOMAINS: frozenset[str] = frozenset(
    {
        "wikipedia.org",
        "wikimedia.org",
        "wiktionary.org",
        "fandom.com",
        "quora.com",
        "reddit.com",
        "medium.com",
        "blogspot.com",
        "wordpress.com",
        "tumblr.com",
        "weebly.com",
        "wixsite.com",
        "sites.google.com",
        "instagram.com",
        "facebook.com",
        "tiktok.com",
        "youtube.com",
        "twitter.com",
        "x.com",
        "linkedin.com",
        "pinterest.com",
        "substack.com",
        "detik.com",
        "kompas.com",
        "cnnindonesia.com",
        "tempo.co",
        "republika.co.id",
        "tribunnews.com",
        "liputan6.com",
        "antaranews.com",
        "kumparan.com",
        "idntimes.com",
    }
)

# Portal regulasi/kementerian yang memang membahas judol tanpa mengoperasikan.
_REGULATOR_DOMAINS: frozenset[str] = frozenset(
    {
        "komdigi.go.id",
        "kominfo.go.id",
        "kemenkominfo.go.id",
        "bareskrim.polri.go.id",
        "ppatk.go.id",
        "ojk.go.id",
        "kemenkeu.go.id",
    }
)

# Suffix domain institusi: berita/edukasi/regulasi, dan bukan operator (walau bisa jadi korban
# hijack — hijack ditangani di classify/, bukan dibuang di sini).
_INSTITUTIONAL_SUFFIXES: tuple[str, ...] = (
    ".go.id",
    ".ac.id",
    ".sch.id",
    ".mil.id",
    ".or.id",
    ".edu",
    ".gov",
    ".ac.uk",
    ".gov.uk",
    ".edu.au",
)

# Google Sites/Apps dan sejenisnya: subdomain platform, bukan domain milik operator.
_HOST_SUFFIX_PLATFORMS: tuple[str, ...] = (
    "sites.google.com",
    "docs.google.com",
    "drive.google.com",
    "forms.gle",
    "notion.site",
    "gitbook.io",
    "readthedocs.io",
    "vercel.app",
    "netlify.app",
    "netlify.lol",
    "web.app",
    "firebaseapp.com",
    "pages.dev",
    "github.io",
    "blogspot.com",
)


@dataclass(frozen=True)
class NoiseDecision:
    """Hasil penyaringan satu target discovery."""

    rejected: bool
    reason: str | None = None
    registrable_domain: str | None = None

    def __bool__(self) -> bool:  # pragma: no cover - kenyamanan pemanggil
        return self.rejected


def _registrable(raw: str) -> str | None:
    try:
        return normalize(raw).registrable_domain
    except InvalidTarget:
        return None


def _host_of(raw: str) -> str | None:
    try:
        return normalize(raw).host
    except InvalidTarget:
        return None


def classify_discovery_noise(raw_target: str) -> NoiseDecision:
    """Tentukan apakah target hasil discovery sebaiknya tidak dijadikan kandidat.

    Hanya menolak sumber yang jelas BUKAN operator: vendor resmi, platform/ensiklopedia,
    media umum, regulator, dan domain institusi. Domain lain (termasuk yang tidak dikenal)
    tetap lolos — penyaringan berbasis penyebutan merek saja tidak boleh menolak domain.
    """
    reg = _registrable(raw_target)
    if reg is None:
        return NoiseDecision(rejected=False)  # biarkan intake menolak sebagai invalid
    host = _host_of(raw_target) or reg

    if reg in _VENDOR_DOMAINS:
        return NoiseDecision(True, "vendor/provider game resmi", reg)
    if reg in _REGULATOR_DOMAINS:
        return NoiseDecision(True, "portal regulator/kementerian", reg)
    if reg in _PLATFORM_AND_REFERENCE_DOMAINS:
        return NoiseDecision(True, "platform/referensi/berita umum", reg)
    if any(host.endswith(sfx) for sfx in _INSTITUTIONAL_SUFFIXES):
        return NoiseDecision(True, "domain institusi pemerintah/akademik", reg)
    if any(host == sfx or host.endswith(f".{sfx}") for sfx in _HOST_SUFFIX_PLATFORMS):
        # Subdomain hosting publik (sites.google.com, foo.pages.dev) = bukan domain milik operator.
        return NoiseDecision(True, "subdomain platform hosting publik", reg)
    if _CT_SPAM_HOST_RE.search(host):
        return NoiseDecision(True, "pola hostname CT spam (double hyphen)", reg)
    judol_on_host = _JUDOL_SUBDOMAIN_TOKEN_RE.search(host)
    judol_on_reg = _JUDOL_SUBDOMAIN_TOKEN_RE.search(reg) if reg else None
    if host != reg and judol_on_host and not judol_on_reg:
        return NoiseDecision(True, "subdomain judol di domain pihak ketiga (CT squat)", reg)
    return NoiseDecision(False, None, reg)


# ---------------------------------------------------------------------------
# Query guard: hasil search engine tidak boleh diisi query yang pasti menghasilkan noise.
# ---------------------------------------------------------------------------

_CT_SPAM_HOST_RE = re.compile(r"--")
_JUDOL_SUBDOMAIN_TOKEN_RE = re.compile(
    r"(?:slot|gacor|maxwin|togel|dewa|rtp|judi|casino|poker)",
    re.IGNORECASE,
)

_NOISE_QUERY_RE = re.compile(
    r"(?:^|\s)(?:site:|inurl:)?(?:"
    r"wikipedia\.org|reddit\.com|komdigi\.go\.id|kominfo\.go\.id|"
    r"detik\.com|kompas\.com|tribunnews\.com|"
    r"pragmaticplay\.com|pgsoft-games\.com"
    r")",
    re.IGNORECASE,
)


def query_targets_noise(query: str) -> bool:
    """True bila query secara eksplisit menyasar domain noise (mis. `site:wikipedia.org`)."""
    return bool(_NOISE_QUERY_RE.search(query or ""))
