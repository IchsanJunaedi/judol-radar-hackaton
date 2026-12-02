"""Kolektor sertifikat TLS & SAN (SSRF-safe: validasi IP publik + konek pinned IP + SNI)."""

import hashlib
import socket
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget, normalize
from app.crawler.safe_fetch import (
    DNSResolutionError,
    ResolverFn,
    SSRFBlockedError,
    validate_url_and_resolve,
)

# Signature: (resolved_ip, port, server_hostname, timeout) -> (peer_cert_dict, der_bytes)
TlsFetchFn = Callable[[str, int, str, float], tuple[dict[str, Any], bytes]]


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class TlsReport:
    host: str
    resolved_ip: str | None = None
    sha256_fingerprint: str | None = None
    subject_cn: str | None = None
    issuer_cn: str | None = None
    issuer_org: str | None = None
    not_before: str | None = None
    not_after: str | None = None
    san_domains: list[str] = field(default_factory=list)
    fetch_status: str = "ok"
    raw_ref: str | None = None
    error: str | None = None
    observed_at: datetime = field(default_factory=_utcnow)


def _rdn_get(rdns: Any, key: str) -> str | None:
    if not isinstance(rdns, (list, tuple)):
        return None
    for rdn in rdns:
        if not isinstance(rdn, (list, tuple)):
            continue
        for item in rdn:
            if isinstance(item, (list, tuple)) and len(item) == 2 and item[0] == key:
                return str(item[1])
    return None


def _default_tls_fetch(
    resolved_ip: str, port: int, server_hostname: str, timeout: float
) -> tuple[dict[str, Any], bytes]:
    ctx = ssl.create_default_context()
    # Untuk OSINT kita tetap mencatat cert bahkan bila expired/self-signed hanya jika fallback,
    # tapi default validasi hostname + SNI aktif agar aman.
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    with socket.create_connection((resolved_ip, port), timeout=timeout) as raw_sock:
        with ctx.wrap_socket(raw_sock, server_hostname=server_hostname) as tls_sock:
            cert_dict = tls_sock.getpeercert() or {}
            der_bytes = tls_sock.getpeercert(binary_form=True) or b""
            return cert_dict, der_bytes


def collect_tls(
    raw_target: str,
    *,
    port: int = 443,
    resolver: ResolverFn | None = None,
    tls_fetch_fn: TlsFetchFn | None = None,
    settings: Settings | None = None,
) -> TlsReport:
    """Ambil metadata TLS & SAN menggunakan koneksi langsung ke IP publik tervalidasi."""
    st = settings or get_settings()
    try:
        norm = normalize(raw_target)
    except InvalidTarget as e:
        return TlsReport(host=str(raw_target), fetch_status="invalid_target", error=str(e))

    url = f"https://{norm.host}" if port == 443 else f"https://{norm.host}:{port}"
    try:
        target = validate_url_and_resolve(
            url, allowed_ports=st.crawler_allowed_ports, resolver=resolver
        )
    except SSRFBlockedError as e:
        return TlsReport(
            host=norm.host, fetch_status="ssrf_blocked", raw_ref=url, error=str(e)
        )
    except DNSResolutionError as e:
        return TlsReport(host=norm.host, fetch_status="dns_error", raw_ref=url, error=str(e))

    fetcher = tls_fetch_fn or _default_tls_fetch
    try:
        cert_dict, der_bytes = fetcher(
            target.resolved_ip, target.port, target.host, st.infra_timeout_seconds
        )
    except TimeoutError:
        return TlsReport(
            host=norm.host,
            resolved_ip=target.resolved_ip,
            fetch_status="timeout",
            raw_ref=f"tls://{target.host}:{target.port}",
            error="TLS handshake timed out",
        )
    except (ssl.SSLError, OSError) as e:
        return TlsReport(
            host=norm.host,
            resolved_ip=target.resolved_ip,
            fetch_status="tls_error",
            raw_ref=f"tls://{target.host}:{target.port}",
            error=f"{type(e).__name__}: {e}",
        )

    fingerprint = hashlib.sha256(der_bytes).hexdigest() if der_bytes else None
    sans: list[str] = []
    for entry in cert_dict.get("subjectAltName") or ():
        if isinstance(entry, (list, tuple)) and len(entry) == 2 and entry[0] == "DNS":
            val = str(entry[1]).strip().lower()
            if val.startswith("*."):
                val = val[2:]
            if val and val not in sans:
                sans.append(val)

    return TlsReport(
        host=norm.host,
        resolved_ip=target.resolved_ip,
        sha256_fingerprint=fingerprint,
        subject_cn=_rdn_get(cert_dict.get("subject"), "commonName"),
        issuer_cn=_rdn_get(cert_dict.get("issuer"), "commonName"),
        issuer_org=_rdn_get(cert_dict.get("issuer"), "organizationName"),
        not_before=cert_dict.get("notBefore"),
        not_after=cert_dict.get("notAfter"),
        san_domains=sans,
        fetch_status="ok",
        raw_ref=f"tls://{target.host}:{target.port}#{fingerprint[:16]}"
        if fingerprint
        else f"tls://{target.host}:{target.port}",
    )
