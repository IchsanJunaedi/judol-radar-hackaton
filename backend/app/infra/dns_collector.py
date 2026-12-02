"""Kolektor DNS (A, AAAA, CNAME, NS, MX) berbasis dnspython dengan validasi IP publik."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import dns.exception
import dns.resolver

from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget, normalize
from app.crawler.safe_fetch import is_public_ip

# Signature: (domain, rdtype) -> list[str]
DnsQueryFn = Callable[[str, str], list[str]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class DnsReport:
    host: str
    registrable_domain: str
    a: list[str] = field(default_factory=list)
    aaaa: list[str] = field(default_factory=list)
    non_public_ips: list[str] = field(default_factory=list)
    cname: list[str] = field(default_factory=list)
    ns: list[str] = field(default_factory=list)
    mx: list[str] = field(default_factory=list)
    fetch_status: str = "ok"
    error: str | None = None
    observed_at: datetime = field(default_factory=_utcnow)

    @property
    def public_ips(self) -> list[str]:
        return [*self.a, *self.aaaa]


def _default_dns_query(domain: str, rdtype: str, timeout: float) -> list[str]:
    resolver = dns.resolver.Resolver()
    resolver.lifetime = timeout
    resolver.timeout = min(timeout, 5.0)
    try:
        answer = resolver.resolve(domain, rdtype)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return []
    except dns.exception.DNSException as e:
        raise RuntimeError(f"DNS {rdtype} error: {e}") from e

    values: list[str] = []
    for rdata in answer:
        if rdtype == "MX":
            val = str(rdata.exchange).rstrip(".").lower()
        else:
            val = str(rdata).rstrip(".").lower()
        if val and val not in values:
            values.append(val)
    return values


def collect_dns(
    raw_target: str,
    *,
    query_fn: DnsQueryFn | None = None,
    settings: Settings | None = None,
) -> DnsReport:
    """Ambil record A, AAAA, CNAME, NS, MX untuk domain; pisahkan IP publik vs non-publik."""
    st = settings or get_settings()
    try:
        norm = normalize(raw_target)
    except InvalidTarget as e:
        return DnsReport(
            host=str(raw_target),
            registrable_domain="",
            fetch_status="invalid_target",
            error=str(e),
        )

    qfn = query_fn or (lambda d, t: _default_dns_query(d, t, st.infra_timeout_seconds))
    errors: list[str] = []

    def _safe_q(domain: str, rdtype: str) -> list[str]:
        try:
            raw_vals = qfn(domain, rdtype)
        except Exception as e:
            errors.append(f"{rdtype}:{e}")
            return []
        cleaned: list[str] = []
        for v in raw_vals:
            item = str(v).strip().rstrip(".").lower()
            if item and item not in cleaned:
                cleaned.append(item)
        return cleaned

    raw_a = _safe_q(norm.host, "A")
    raw_aaaa = _safe_q(norm.host, "AAAA")
    cname = _safe_q(norm.host, "CNAME")
    # NS & MX sering berada di registrable_domain bila host adalah subdomain
    ns = _safe_q(norm.host, "NS") or (
        _safe_q(norm.registrable_domain, "NS") if norm.host != norm.registrable_domain else []
    )
    mx = _safe_q(norm.host, "MX") or (
        _safe_q(norm.registrable_domain, "MX") if norm.host != norm.registrable_domain else []
    )

    pub_a: list[str] = []
    pub_aaaa: list[str] = []
    non_pub: list[str] = []
    for ip in raw_a:
        (pub_a if is_public_ip(ip) else non_pub).append(ip)
    for ip in raw_aaaa:
        (pub_aaaa if is_public_ip(ip) else non_pub).append(ip)

    has_any = bool(pub_a or pub_aaaa or cname or ns or mx or non_pub)
    status = "ok" if has_any else ("error" if errors else "empty")
    return DnsReport(
        host=norm.host,
        registrable_domain=norm.registrable_domain,
        a=pub_a,
        aaaa=pub_aaaa,
        non_public_ips=non_pub,
        cname=cname,
        ns=ns,
        mx=mx,
        fetch_status=status,
        error="; ".join(errors) if errors else None,
    )
