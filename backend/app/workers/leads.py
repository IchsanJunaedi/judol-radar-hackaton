"""Ekstraksi & auto-intake lead outbound/redirect dari hasil crawl (terbatas depth & anti-noise)."""

import re
from dataclasses import dataclass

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

    # 1. Cross-domain redirect — hanya dari parent yang sudah kuat (bukan redirector CT/random).
    if expand_leads:
        for hop in out.fetch.redirect_chain:
            _add(hop.location, "crawl_redirect")
        _add(out.fetch.final_url, "crawl_redirect")
        if out.parsed.meta_refresh_url:
            _add(out.parsed.meta_refresh_url, "crawl_redirect")
        for js_url in out.parsed.js_redirect_urls:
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
    next_depth = current_depth + 1
    for lead in leads:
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
