"""Kolektor RDAP gratis melalui safe_fetch (registrar, status, tanggal registrasi, nameserver)."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget, normalize
from app.crawler.safe_fetch import (
    DNSResolutionError,
    ResolverFn,
    ResponseTooLargeError,
    SSRFBlockedError,
    TooManyRedirectsError,
    safe_fetch,
)

RDAP_MAX_BYTES = 512_000  # 512 KB


def _utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass
class RdapReport:
    registrable_domain: str
    registrar: str | None = None
    statuses: list[str] = field(default_factory=list)
    nameservers: list[str] = field(default_factory=list)
    registered_at: str | None = None
    updated_at: str | None = None
    expires_at: str | None = None
    fetch_status: str = "ok"
    raw_ref: str | None = None
    error: str | None = None
    observed_at: datetime = field(default_factory=_utcnow)


def _extract_registrar(entities: Any) -> str | None:
    if not isinstance(entities, list):
        return None
    for ent in entities:
        if not isinstance(ent, dict):
            continue
        roles = [str(r).lower() for r in (ent.get("roles") or [])]
        if "registrar" not in roles:
            continue
        vcard = ent.get("vcardArray")
        if isinstance(vcard, list) and len(vcard) >= 2 and isinstance(vcard[1], list):
            for prop in vcard[1]:
                if isinstance(prop, list) and len(prop) >= 4 and str(prop[0]).lower() == "fn":
                    val = str(prop[3]).strip()
                    if val:
                        return val
        if ent.get("handle"):
            return str(ent["handle"]).strip()
    return None


def collect_rdap(
    raw_target: str,
    *,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
    resolver: ResolverFn | None = None,
) -> RdapReport:
    """Ambil metadata RDAP registrable domain melalui safe_fetch."""
    st = settings or get_settings()
    try:
        norm = normalize(raw_target)
    except InvalidTarget as e:
        return RdapReport(
            registrable_domain=str(raw_target),
            fetch_status="invalid_target",
            error=str(e),
        )

    base = st.infra_rdap_base_url.rstrip("/")
    url = f"{base}/{norm.registrable_domain}"

    try:
        resp = safe_fetch(
            url,
            headers={"Accept": "application/rdap+json, application/json"},
            timeout=st.infra_timeout_seconds,
            max_bytes=RDAP_MAX_BYTES,
            max_redirects=5,
            resolver=resolver,
            client=client,
            settings=st,
        )
    except SSRFBlockedError as e:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="ssrf_blocked",
            raw_ref=url,
            error=str(e),
        )
    except (DNSResolutionError, ResponseTooLargeError, TooManyRedirectsError) as e:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="error",
            raw_ref=url,
            error=str(e),
        )
    except httpx.TimeoutException:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="timeout",
            raw_ref=url,
            error="RDAP request timed out",
        )
    except httpx.HTTPError as e:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="network_error",
            raw_ref=url,
            error=f"{type(e).__name__}: {e}",
        )

    if resp.status_code == 404:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="not_found",
            raw_ref=resp.final_url,
        )
    if resp.status_code == 429:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="rate_limited",
            raw_ref=resp.final_url,
            error="RDAP HTTP 429",
        )
    if resp.status_code != 200:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="http_error",
            raw_ref=resp.final_url,
            error=f"RDAP HTTP {resp.status_code}",
        )

    try:
        data = json.loads(resp.body.decode("utf-8", errors="replace"))
    except ValueError as e:
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="parse_error",
            raw_ref=resp.final_url,
            error=f"invalid RDAP JSON: {e}",
        )

    if not isinstance(data, dict):
        return RdapReport(
            registrable_domain=norm.registrable_domain,
            fetch_status="parse_error",
            raw_ref=resp.final_url,
            error="RDAP payload is not an object",
        )

    statuses = [str(s).strip() for s in (data.get("status") or []) if str(s).strip()]
    nameservers: list[str] = []
    for ns in data.get("nameservers") or []:
        if isinstance(ns, dict) and ns.get("ldhName"):
            val = str(ns["ldhName"]).strip().rstrip(".").lower()
            if val and val not in nameservers:
                nameservers.append(val)

    reg_at = upd_at = exp_at = None
    for ev in data.get("events") or []:
        if not isinstance(ev, dict):
            continue
        action = str(ev.get("eventAction") or "").lower()
        dt = str(ev.get("eventDate") or "").strip() or None
        if action == "registration" and not reg_at:
            reg_at = dt
        elif action in ("last changed", "last update of rdap database") and not upd_at:
            upd_at = dt
        elif action == "expiration" and not exp_at:
            exp_at = dt

    return RdapReport(
        registrable_domain=norm.registrable_domain,
        registrar=_extract_registrar(data.get("entities")),
        statuses=statuses,
        nameservers=nameservers,
        registered_at=reg_at,
        updated_at=upd_at,
        expires_at=exp_at,
        fetch_status="ok",
        raw_ref=resp.final_url,
    )
