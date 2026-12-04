"""Ekstraksi & auto-intake lead outbound/redirect dari hasil crawl (terbatas depth & anti-noise)."""

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget, normalize
from app.db.models import Candidate
from app.infra.expansion import ExpansionController
from app.infra.graph import InfraGraph
from app.intake import service as intake
from app.workers.runner import AnalysisPipelineOutput

# Domain umum/platform yang tidak boleh dijadikan kandidat judol dari outbound link biasa.
_NOISE_REGISTRABLE_DOMAINS: frozenset[str] = frozenset(
    {
        "ampproject.org",
        "apple.com",
        "cloudflare.com",
        "direct.ad",
        "discord.com",
        "discord.gg",
        "facebook.com",
        "fb.com",
        "github.com",
        "github.io",
        "google.com",
        "googleapis.com",
        "googletagmanager.com",
        "googleusercontent.com",
        "gstatic.com",
        "iana.org",
        "instagram.com",
        "jsdelivr.net",
        "lc.chat",
        "line.me",
        "linkedin.com",
        "livechat.com",
        "microsoft.com",
        "mozilla.org",
        "samsung.com",
        "schema.org",
        "srgchat.chat",
        "t.me",
        "tawk.to",
        "telegram.me",
        "telegram.org",
        "tiktok.com",
        "twitter.com",
        "unpkg.com",
        "w3.org",
        "wa.me",
        "whatsapp.com",
        "wikipedia.org",
        "x.com",
        "youtu.be",
        "youtube.com",
    }
)


def _is_noise_domain(reg: str | None) -> bool:
    return (reg or "").lower().strip(".") in _NOISE_REGISTRABLE_DOMAINS

_CTA_OR_JUDOL_HINT_RE = re.compile(
    r"\b(?:daftar|login|register|masuk|main|claim|klaim|bonus|slot|togel|casino|"
    r"gacor|maxwin|rtp|alternatif|link[-_ ]?resmi|situs[-_ ]?resmi|bandar|jackpot)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CrawlLead:
    url: str
    host: str
    registrable_domain: str
    method: str  # crawl_redirect | crawl_ad_lead | crawl_outbound_cta | crawl_outbound_link


def _is_decoy_404_url(raw_url: str) -> bool:
    """Deteksi redirect cloaking ke halaman 404/error generik (mis. samsung.com/id/common/404.html)."""
    low = raw_url.strip().lower().split("?", 1)[0].rstrip("/")
    return low.endswith("/404") or low.endswith("/404.html") or low.endswith("/404.php")


def _resolve_cta_redirect(raw_url: str, *, referer: str, settings: Settings) -> str | None:
    """Ikuti HTTP redirect dari CTA/shortlink (mis. kolong.vip -> kolongtoto.games) via safe_fetch."""
    try:
        from app.crawler.safe_fetch import safe_fetch

        resp = safe_fetch(
            raw_url,
            headers={"Referer": referer},
            timeout=5.0,
            max_bytes=65536,
            max_redirects=5,
            settings=settings,
        )
        if resp.final_url and resp.final_url != raw_url:
            return resp.final_url
    except Exception:
        return None
    return None


def _try_normalize(raw: str) -> tuple[str, str, str] | None:
    try:
        n = normalize(raw)
    except InvalidTarget:
        return None
    if n.registrable_domain in _NOISE_REGISTRABLE_DOMAINS:
        return None
    return n.url, n.host, n.registrable_domain


def extract_crawl_leads(
    out: AnalysisPipelineOutput,
    *,
    source_url: str,
    max_leads: int = 10,
    min_risk_score: float = 10.0,
) -> list[CrawlLead]:
    """Pilih kandidat domain eksternal bernilai tinggi dari redirect, ad lead, dan outbound link."""
    if max_leads <= 0:
        return []

    parent_reg = out.parsed.base_registrable_domain
    if not parent_reg:
        parent_norm = _try_normalize(source_url)
        parent_reg = parent_norm[2] if parent_norm else None

    leads: list[CrawlLead] = []
    seen_hosts: set[str] = set()
    parent_risk = out.classification.risk_score
    parent_operator = out.classification.suspected_operator
    expand_leads = parent_operator or parent_risk >= min_risk_score

    def _add(raw_url: str, method: str) -> None:
        if len(leads) >= max_leads:
            return
        norm = _try_normalize(raw_url)
        if norm is None:
            return
        url, host, reg = norm
        if parent_reg and reg == parent_reg:
            return
        if host in seen_hosts:
            return
        seen_hosts.add(host)
        leads.append(CrawlLead(url=url, host=host, registrable_domain=reg, method=method))

    # 1. Cross-domain redirect: selalu catat jika ada HTTP redirect chain (termasuk jika tujuan 403/WAF),
    # sedangkan meta-refresh / JS redirect hanya dari parent yang cukup berisiko (dan bukan decoy 404).
    if out.fetch.redirect_chain:
        for hop in out.fetch.redirect_chain:
            _add(hop.location, "crawl_redirect")
        _add(out.fetch.final_url, "crawl_redirect")

    if expand_leads:
        if not out.fetch.redirect_chain:
            _add(out.fetch.final_url, "crawl_redirect")
        if out.parsed.meta_refresh_url and not _is_decoy_404_url(out.parsed.meta_refresh_url):
            _add(out.parsed.meta_refresh_url, "crawl_redirect")
        for js_url in out.parsed.js_redirect_urls:
            if not _is_decoy_404_url(js_url):
                _add(js_url, "crawl_redirect")

    # 2. Passive ad landing leads (sudah disaring dari analytics/CDN/ad network).
    if expand_leads:
        for ad_lead in out.ads.landing_leads:
            _add(ad_lead, "crawl_ad_lead")

    # 3. Outbound links: prioritaskan CTA daftar/login/judol; link lain jika parent cukup berisiko.
    for link in out.parsed.links:
        if not link.is_external:
            continue
        text_and_url = f"{link.text} {link.image_alt or ''} {link.url}"
        if _CTA_OR_JUDOL_HINT_RE.search(text_and_url):
            _add(link.url, "crawl_outbound_cta")

    if parent_risk >= min_risk_score:
        for link in out.parsed.links:
            if link.is_external:
                _add(link.url, "crawl_outbound_link")

    return leads


def enqueue_crawl_leads(
    db: Session,
    parent: Candidate,
    out: AnalysisPipelineOutput,
    *,
    current_depth: int = 0,
    settings: Settings | None = None,
    commit: bool = False,
) -> list[str]:
    """Masukkan lead hasil crawl ke intake dengan batas depth & fan-out."""
    st = settings or get_settings()
    if not st.crawl_lead_auto_enqueue or current_depth >= st.crawl_lead_max_depth:
        return []

    leads = extract_crawl_leads(
        out,
        source_url=parent.first_url,
        max_leads=st.crawl_lead_max_per_page,
        min_risk_score=st.crawl_lead_min_risk_score,
    )
    created_hosts: list[str] = []
    seen_ingested: set[str] = set()
    next_depth = current_depth + 1
    expanded_leads: list[CrawlLead] = list(leads)

    # Masukkan juga host tujuan akhir redirect (final_url) bila berbeda dari host induk.
    if out.classification.risk_score >= st.crawl_lead_min_risk_score and out.fetch.final_url:
        fin_norm = _try_normalize(out.fetch.final_url)
        if fin_norm is not None:
            f_url, f_host, f_reg = fin_norm
            if (
                f_host != parent.host
                and f_host.removeprefix("www.") != parent.host.removeprefix("www.")
                and not _is_noise_domain(f_reg)
                and not _is_protected_public_domain(f_host)
            ):
                expanded_leads.append(
                    CrawlLead(url=f_url, host=f_host, registrable_domain=f_reg, method="crawl_redirect")
                )

    # Resolusi 1-langkah untuk CTA/ad-lead (mis. kolong.vip/diamond -> kolongtoto.games)
    for lead in leads:
        if lead.method not in ("crawl_ad_lead", "crawl_outbound_cta"):
            continue
        final_target = _resolve_cta_redirect(lead.url, referer=parent.first_url, settings=st)
        if not final_target:
            continue
        norm = _try_normalize(final_target)
        if norm is None:
            continue
        f_url, f_host, f_reg = norm
        if f_host != lead.host and f_host != parent.host and not _is_noise_domain(f_reg):
            expanded_leads.append(
                CrawlLead(url=f_url, host=f_host, registrable_domain=f_reg, method="crawl_redirect")
            )

    for lead in expanded_leads:
        if lead.host in seen_ingested:
            continue
        seen_ingested.add(lead.host)
        try:
            with db.begin_nested():
                res = intake.ingest(
                    db,
                    lead.url,
                    source="crawl_lead",
                    method=lead.method,
                    raw_ref=parent.first_url,
                    job_depth=next_depth,
                    commit=False,
                )
        except InvalidTarget:
            continue
        if res.created:
            created_hosts.append(res.candidate.host)
    if commit:
        db.commit()
    return created_hosts


_PROTECTED_PUBLIC_SUFFIXES: tuple[str, ...] = (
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


def _is_protected_public_domain(host: str) -> bool:
    h = host.lower().strip(".")
    return any(h.endswith(sfx) or h == sfx.lstrip(".") for sfx in _PROTECTED_PUBLIC_SUFFIXES)


def enqueue_infra_leads(
    db: Session,
    parent: Candidate,
    out: AnalysisPipelineOutput,
    *,
    current_depth: int = 0,
    settings: Settings | None = None,
    commit: bool = False,
) -> list[str]:
    """Ekspansi domain serumpun dari TLS SAN/CNAME/NS/IP non-CDN khusus kandidat berisiko tinggi."""
    st = settings or get_settings()
    if not st.infra_lead_auto_enqueue or current_depth >= st.crawl_lead_max_depth:
        return []
    if out.classification.risk_score < st.infra_lead_min_risk_score:
        return []
    if out.classification.likely_false_positive:
        return []
    if _is_protected_public_domain(parent.host):
        return []

    # Graf dari DB (semua edge historis) ∪ edge halaman ini.
    #
    # Bug lama: hanya memakai `out.infra_edges` (edge satu halaman), sehingga kandidat baru
    # tidak pernah ditautkan ke kandidat lain yang berbagi IP/ASN/NS/cert — justru relasi
    # antar-kandidat inilah yang menemukan domain mirror. Edge halaman ini tetap di-union
    # agar pemanggil yang belum mem-persist edge (unit test) tetap berperilaku sama.
    graph = InfraGraph.from_db(db)
    graph.add_edges(out.infra_edges)
    ctrl = ExpansionController(
        max_depth=1,
        max_fanout=st.infra_lead_max_per_candidate,
        budget=st.infra_lead_max_per_candidate,
        skip_shared_infra=True,
        settings=st,
    )
    expansion = ctrl.expand(graph, [parent.host])

    created_hosts: list[str] = []
    next_depth = current_depth + 1
    for lead in expansion.leads:
        if _is_protected_public_domain(lead.domain):
            continue
        try:
            with db.begin_nested():
                res = intake.ingest(
                    db,
                    lead.domain,
                    source="infra_expansion",
                    method=f"infra_{lead.pivot_type}",
                    raw_ref=f"{parent.host}->{lead.pivot_type}:{lead.pivot_value}",
                    job_depth=next_depth,
                    commit=False,
                )
        except InvalidTarget:
            continue
        if res.created:
            created_hosts.append(res.candidate.host)
    if commit:
        db.commit()
    return created_hosts


_MIRROR_TLDS: tuple[str, ...] = (
    "com",
    "net",
    "org",
    "site",
    "online",
    "fun",
    "vip",
    "xyz",
    "link",
    "co",
    "club",
    "win",
    "pro",
    "top",
    "cc",
    "io",
    "asia",
    "click",
    "store",
    "live",
)
_BRAND_NUMBER_SUFFIXES = {"69", "77", "88", "99"}


def _probe_live_mirror(host: str) -> str | None:
    import socket

    import httpx

    try:
        socket.gethostbyname(host)
    except OSError:
        return None
    url = f"https://{host}/"
    try:
        with httpx.Client(timeout=4.0, follow_redirects=False, verify=False) as client:
            resp = client.get(url, headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code < 500:
                return url
    except httpx.HTTPError:
        return None
    return None


def enqueue_mirror_variants(
    db: Session,
    parent: Candidate,
    out: AnalysisPipelineOutput,
    *,
    current_depth: int = 0,
    settings: Settings | None = None,
    commit: bool = False,
    probe_fn: Any = None,
) -> list[str]:
    """Probe variasi TLD dan seri angka untuk domain berisiko tinggi (depth 0 saja)."""
    import re
    from concurrent.futures import ThreadPoolExecutor

    st = settings or get_settings()
    has_domain_hint = bool(_AUTO_APPROVE_DOMAIN_HINT_RE.search(parent.host or ""))
    if (
        not st.crawl_lead_auto_enqueue
        or current_depth > 0
        or (out.classification.risk_score < 60 and not has_domain_hint)
        or out.classification.likely_false_positive
        or out.classification.possible_hijack_victim
        or _is_protected_public_domain(parent.host)
        or _is_noise_domain(parent.registrable_domain)
    ):
        return []

    reg = (parent.registrable_domain or "").lower()
    if "." not in reg:
        return []
    label, tld = reg.split(".", 1)
    if len(label) < 4:
        return []

    candidates_to_probe: list[str] = []
    for alt_tld in _MIRROR_TLDS:
        cand_host = f"{label}.{alt_tld}"
        if cand_host != parent.host and cand_host != reg:
            candidates_to_probe.append(cand_host)

    m = re.match(r"^([a-z0-9-]{3,}?)([0-9]{1,2})$", label)
    if m and m.group(2) not in _BRAND_NUMBER_SUFFIXES:
        prefix = m.group(1)
        for num in range(1, 26):
            cand_host = f"{prefix}{num}.{tld}"
            if cand_host != parent.host and cand_host != reg:
                candidates_to_probe.append(cand_host)

    if not candidates_to_probe:
        return []

    probe = probe_fn or _probe_live_mirror
    with ThreadPoolExecutor(max_workers=12) as pool:
        live_urls = [u for u in pool.map(probe, candidates_to_probe) if u]

    created_hosts: list[str] = []
    next_depth = current_depth + 1
    for url in live_urls:
        try:
            with db.begin_nested():
                res = intake.ingest(
                    db,
                    url,
                    source="mirror_probe",
                    method="tld_or_number_probe",
                    raw_ref=parent.first_url,
                    job_depth=next_depth,
                    commit=False,
                )
        except InvalidTarget:
            continue
        if res.created:
            created_hosts.append(res.candidate.host)
    if commit:
        db.commit()
    return created_hosts


_AUTO_APPROVE_DOMAIN_HINT_RE = re.compile(
    r"(slot|togel|toto|gacor|maxwin|hok[iy]|cuan|jud[io]|casino|poker|168|138|303|88|77|99|(?<![a-z])(?:rtp|bet|jack|wd|jp|4d)(?![a-z]))",
    re.IGNORECASE,
)


def maybe_auto_approve_candidate(
    db: Session,
    candidate: Candidate,
    out: AnalysisPipelineOutput,
    *,
    settings: Settings | None = None,
    commit: bool = False,
) -> bool:
    """Promosikan kandidat ke REVIEWED otomatis bila memenuhi ambang ketat operator judol."""
    from app.core.status import CandidateStatus
    from app.crawler.http_crawler import CrawlFetchStatus

    st = settings or get_settings()
    if st.auto_approve_min_risk_score <= 0:
        return False
    if candidate.status in (
        CandidateStatus.ACCEPTED.value,
        CandidateStatus.REJECTED.value,
        CandidateStatus.REVIEWED.value,
    ):
        return False
    if out.fetch.fetch_status != CrawlFetchStatus.OK:
        return False
    if out.fetch.status_code is None or not (200 <= out.fetch.status_code < 400):
        return False
    if out.classification.risk_score < st.auto_approve_min_risk_score:
        return False
    if not out.classification.suspected_operator:
        return False
    if _is_protected_public_domain(candidate.host):
        return False

    has_op_form = any(
        h.code == "structure_operator_form" for h in out.classification.positive_signals
    )
    has_domain_hint = bool(_AUTO_APPROVE_DOMAIN_HINT_RE.search(candidate.host or ""))
    if not (has_op_form or has_domain_hint):
        return False

    candidate.status = CandidateStatus.REVIEWED.value
    candidate.decision_source = "auto_engine"
    candidate.needs_investigation = False
    candidate.version += 1
    if commit:
        db.commit()
    return True
