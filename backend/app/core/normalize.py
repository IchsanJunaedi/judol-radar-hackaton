"""Normalisasi URL/domain — satu-satunya tempat logika kanonisasi.

Keputusan:
- Input boleh URL penuh, domain polos, atau bentuk defanged (hxxp, [.]).
- Host dikanonisasi: lowercase, IDNA/punycode, tanpa trailing dot, tanpa port/userinfo.
- Awalan "www." dibuang untuk kunci dedup (www.x.com == x.com).
- IP literal, localhost, dan host tanpa TLD publik ditolak (bukan kandidat domain).
"""

import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

import tldextract

# Offline: pakai snapshot PSL bawaan paket, tanpa request jaringan.
_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)

_LABEL_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
MAX_INPUT_LEN = 2048


class InvalidTarget(ValueError):
    pass


@dataclass(frozen=True)
class NormalizedTarget:
    host: str  # kunci dedup, mis. "example.com"
    registrable_domain: str  # mis. "example.com" untuk "a.b.example.com"
    url: str  # URL kanonis (tanpa fragment), mis. "http://example.com/path"


def _defang(s: str) -> str:
    s = s.strip().strip("\"'<>")
    s = re.sub(r"^hxxp(s?)://", r"http\1://", s, flags=re.IGNORECASE)
    s = re.sub(r"^h\*\*p(s?)://", r"http\1://", s, flags=re.IGNORECASE)
    return s.replace("[.]", ".").replace("(.)", ".").replace("[:]", ":")


def normalize(raw: str) -> NormalizedTarget:
    if not isinstance(raw, str) or not raw.strip():
        raise InvalidTarget("empty input")
    if len(raw) > MAX_INPUT_LEN:
        raise InvalidTarget("input too long")
    s = _defang(raw)
    if re.search(r"\s", s):
        raise InvalidTarget("whitespace in input")
    if not _SCHEME_RE.match(s):
        s = "http://" + s.lstrip("/")
    try:
        parts = urlsplit(s)
        hostname = parts.hostname
        parts.port  # noqa: B018 - memicu ValueError bila port tidak valid
    except ValueError as e:
        raise InvalidTarget(f"unparseable: {e}") from e
    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidTarget("unsupported scheme")
    if not hostname:
        raise InvalidTarget("no host")

    host = hostname.strip(".").lower()
    try:
        ipaddress.ip_address(host)
        raise InvalidTarget("IP literal is not a domain candidate")
    except ValueError as e:
        if isinstance(e, InvalidTarget):
            raise
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as e:
        raise InvalidTarget("invalid IDNA host") from e
    if len(host) > 253 or any(not _LABEL_RE.match(lbl) for lbl in host.split(".")):
        raise InvalidTarget("invalid host label")
    if host.startswith("www.") and host.count(".") >= 2:
        host = host[4:]

    ext = _extract(host)
    if not ext.domain or not ext.suffix:
        raise InvalidTarget("no public suffix (not a registrable domain)")
    registrable = f"{ext.domain}.{ext.suffix}"

    path = parts.path or "/"
    url = f"{parts.scheme.lower()}://{host}{path}"
    if parts.query:
        url += f"?{parts.query}"
    return NormalizedTarget(host=host, registrable_domain=registrable, url=url)
