"""Ekstraktor subdomain publik dari crt.sh dan TLS SAN (MVP: hanya dari crt.sh & SAN)."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from app.core.normalize import InvalidTarget, normalize
from app.discovery.sources.crtsh import CrtShSource
from app.infra.tls_collector import TlsReport


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class SubdomainLeadReport:
    registrable_domain: str
    subdomains: list[str] = field(default_factory=list)
    cross_domain_san_leads: list[str] = field(default_factory=list)
    fetch_status: str = "ok"
    sources_used: list[str] = field(default_factory=list)
    error: str | None = None
    observed_at: datetime = field(default_factory=_utcnow)


def collect_subdomains(
    raw_target: str,
    *,
    crtsh_source: CrtShSource | None = None,
    tls_report: TlsReport | None = None,
    limit: int = 100,
) -> SubdomainLeadReport:
    """Gabungkan lead subdomain dari crt.sh (%.domain) dan SAN sertifikat TLS."""
    try:
        norm = normalize(raw_target)
    except InvalidTarget as e:
        return SubdomainLeadReport(
            registrable_domain=str(raw_target), fetch_status="invalid_target", error=str(e)
        )

    reg = norm.registrable_domain
    subdomains: list[str] = []
    cross_san: list[str] = []
    sources_used: list[str] = []
    error: str | None = None

    def _classify(raw_host: str) -> None:
        try:
            n = normalize(raw_host)
        except InvalidTarget:
            return
        if n.registrable_domain == reg:
            if n.host != reg and n.host not in subdomains:
                subdomains.append(n.host)
        elif n.host not in cross_san:
            cross_san.append(n.host)

    if tls_report is not None and tls_report.san_domains:
        sources_used.append("tls_san")
        for san in tls_report.san_domains:
            _classify(san)

    if crtsh_source is not None:
        res = crtsh_source.discover(query=f"%.{reg}", limit=limit)
        sources_used.append("crtsh")
        if res.ok:
            for rec in res.records:
                _classify(rec.raw_target)
        else:
            error = res.error or f"crtsh:{res.fetch_status.value}"

    status = "ok" if (subdomains or cross_san or error is None) else "partial_error"
    return SubdomainLeadReport(
        registrable_domain=reg,
        subdomains=subdomains[:limit],
        cross_domain_san_leads=cross_san[:limit],
        fetch_status=status,
        sources_used=sources_used,
        error=error,
    )
