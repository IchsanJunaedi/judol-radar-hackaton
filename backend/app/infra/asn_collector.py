"""Kolektor ASN gratis via Team Cymru DNS (origin.asn.cymru.com) tanpa API key berbayar."""

import ipaddress
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import dns.exception
import dns.resolver

from app.core.config import Settings, get_settings
from app.crawler.safe_fetch import is_public_ip

TxtQueryFn = Callable[[str], list[str]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class AsnReport:
    ip: str
    asn: str | None = None  # format "AS13335"
    prefix: str | None = None
    country: str | None = None
    registry: str | None = None
    as_name: str | None = None
    fetch_status: str = "ok"
    source: str = "team_cymru_dns"
    raw_ref: str | None = None
    error: str | None = None
    observed_at: datetime = field(default_factory=_utcnow)


def _cymru_origin_qname(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    if isinstance(ip_obj, ipaddress.IPv4Address):
        rev = ".".join(reversed(str(ip_obj).split(".")))
        return f"{rev}.origin.asn.cymru.com"
    # IPv6 nibble-reversed
    nibbles = ".".join(reversed(ip_obj.exploded.replace(":", "")))
    return f"{nibbles}.origin6.asn.cymru.com"


def _default_txt_query(qname: str, timeout: float) -> list[str]:
    resolver = dns.resolver.Resolver()
    resolver.lifetime = timeout
    resolver.timeout = min(timeout, 5.0)
    try:
        answer = resolver.resolve(qname, "TXT")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return []
    except dns.exception.DNSException as e:
        raise RuntimeError(str(e)) from e
    out: list[str] = []
    for rdata in answer:
        txt = b"".join(rdata.strings).decode("utf-8", errors="replace").strip()
        if txt:
            out.append(txt)
    return out


def collect_asn(
    ip_str: str,
    *,
    txt_query_fn: TxtQueryFn | None = None,
    settings: Settings | None = None,
) -> AsnReport:
    """Lookup ASN untuk satu IP publik lewat Team Cymru DNS (gratis, ringan)."""
    st = settings or get_settings()
    cleaned = (ip_str or "").strip()
    if not is_public_ip(cleaned):
        return AsnReport(
            ip=cleaned,
            fetch_status="ssrf_blocked",
            error="non-public IP rejected for ASN lookup",
        )

    ip_obj = ipaddress.ip_address(cleaned)
    qname = _cymru_origin_qname(ip_obj)
    qfn = txt_query_fn or (lambda q: _default_txt_query(q, st.infra_timeout_seconds))

    try:
        origin_rows = qfn(qname)
    except Exception as e:
        return AsnReport(
            ip=cleaned,
            fetch_status="error",
            raw_ref=f"dns_txt:{qname}",
            error=str(e),
        )

    if not origin_rows:
        return AsnReport(ip=cleaned, fetch_status="empty", raw_ref=f"dns_txt:{qname}")

    # Format Team Cymru: "13335 | 104.16.0.0/13 | US | arin | 2014-03-28"
    parts = [p.strip() for p in origin_rows[0].split("|")]
    raw_asn = parts[0].split()[0] if parts and parts[0] else ""
    if not raw_asn.isdigit():
        return AsnReport(
            ip=cleaned,
            fetch_status="parse_error",
            raw_ref=f"dns_txt:{qname}",
            error=f"unexpected Cymru TXT: {origin_rows[0][:120]}",
        )

    asn = f"AS{raw_asn}"
    prefix = parts[1] if len(parts) > 1 and parts[1] else None
    country = parts[2] if len(parts) > 2 and parts[2] else None
    registry = parts[3] if len(parts) > 3 and parts[3] else None

    as_name: str | None = None
    try:
        desc_rows = qfn(f"{asn}.asn.cymru.com")
        if desc_rows:
            # Format: "13335 | US | arin | 2010-07-14 | CLOUDFLARENET, US"
            dparts = [p.strip() for p in desc_rows[0].split("|")]
            if len(dparts) >= 5 and dparts[4]:
                as_name = dparts[4]
    except Exception:
        as_name = None

    return AsnReport(
        ip=cleaned,
        asn=asn,
        prefix=prefix,
        country=country,
        registry=registry,
        as_name=as_name,
        fetch_status="ok",
        raw_ref=f"dns_txt:{qname}",
    )
