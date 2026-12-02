from sqlalchemy import select

from app.ads.analyzer import AdAnalysisReport
from app.classify import ClassificationResult
from app.classify.scorer import PriorityBand
from app.core.config import Settings
from app.crawler.http_crawler import CrawlFetchResult, CrawlFetchStatus, RedirectHop
from app.crawler.parser import ExtractedLink, ParsedPage
from app.crawler.redirect import RedirectSummary
from app.db.models import Candidate, Job, Observation
from app.evidence import EvidenceBundle
from app.infra.dns_collector import DnsReport
from app.infra.graph import EdgeType, InfraEdgeRecord, NodeType
from app.infra.tls_collector import TlsReport
from app.intake import service as intake
from app.workers.leads import enqueue_crawl_leads, enqueue_infra_leads, extract_crawl_leads
from app.workers.runner import AnalysisPipelineOutput


def _make_output(
    *,
    url: str = "https://amp.pages.dev/",
    final_url: str = "https://amp.pages.dev/",
    redirect_chain: list[RedirectHop] | None = None,
    meta_refresh_url: str | None = None,
    js_redirect_urls: list[str] | None = None,
    links: list[ExtractedLink] | None = None,
    landing_leads: list[str] | None = None,
    risk_score: float = 0.0,
    suspected_operator: bool | None = None,
) -> AnalysisPipelineOutput:
    parsed = ParsedPage(
        base_url=final_url,
        base_host="amp.pages.dev",
        base_registrable_domain="pages.dev",
        links=links or [],
        meta_refresh_url=meta_refresh_url,
        js_redirect_urls=js_redirect_urls or [],
    )
    fetch = CrawlFetchResult(
        url=url,
        final_url=final_url,
        fetch_status=CrawlFetchStatus.OK,
        status_code=200,
        redirect_chain=redirect_chain or [],
    )
    cls = ClassificationResult(
        url=final_url,
        host="amp.pages.dev",
        risk_score=risk_score,
        raw_positive_score=risk_score,
        fp_penalty=0.0,
        priority=PriorityBand.LOW,
        suspected_operator=(
            suspected_operator if suspected_operator is not None else risk_score >= 30.0
        ),
        likely_false_positive=False,
    )
    return AnalysisPipelineOutput(
        fetch=fetch,
        parsed=parsed,
        redirects=RedirectSummary(initial_url=url, final_url=final_url),
        ads=AdAnalysisReport(
            page_url=final_url,
            page_registrable_domain="pages.dev",
            landing_leads=landing_leads or [],
        ),
        dns=DnsReport(host="amp.pages.dev", registrable_domain="pages.dev"),
        asns=[],
        tls=TlsReport(host="amp.pages.dev"),
        infra_edges=[],
        classification=cls,
        bundle=EvidenceBundle(candidate_host="amp.pages.dev", url=url, final_url=final_url),
    )


def test_extract_leads_follows_redirects_and_filters_noise():
    out = _make_output(
        final_url="https://target-utama.com/daftar",
        redirect_chain=[
            RedirectHop(
                status_code=302,
                url="https://amp.pages.dev/",
                location="https://hop.xyz/",
                resolved_ip="93.184.216.34",
            )
        ],
        js_redirect_urls=[
            "https://wa.me/628123456",
            "https://t.me/judolcs",
            "https://main-operator.vip/",
        ],
        landing_leads=["https://ads-target.net/promo", "https://google.com/search?q=slot"],
        links=[
            ExtractedLink(url="https://amp.pages.dev/internal", text="Daftar", is_external=False),
            ExtractedLink(url="https://sub.pages.dev/other", text="Login", is_external=True),
            ExtractedLink(
                url="https://daftar-bandar.com/reg", text="Daftar Sekarang", is_external=True
            ),
            ExtractedLink(url="https://random-blog.org/about", text="About Us", is_external=True),
        ],
        risk_score=5.0,
        suspected_operator=True,
    )
    leads = extract_crawl_leads(
        out, source_url="https://amp.pages.dev/", max_leads=10, min_risk_score=10.0
    )
    hosts = [x.host for x in leads]
    assert "hop.xyz" in hosts
    assert "target-utama.com" in hosts
    assert "main-operator.vip" in hosts
    assert "ads-target.net" in hosts
    assert "daftar-bandar.com" in hosts
    assert "wa.me" not in hosts
    assert "t.me" not in hosts
    assert "google.com" not in hosts
    assert "sub.pages.dev" not in hosts  # same registrable_domain (pages.dev)
    assert "random-blog.org" not in hosts  # generic external link skipped when risk_score < 10


def test_extract_leads_includes_generic_links_when_high_risk_and_caps_count():
    links = [
        ExtractedLink(url=f"https://partner{i}.com/", text="Partner", is_external=True)
        for i in range(6)
    ]
    out = _make_output(links=links, risk_score=35.0)
    leads = extract_crawl_leads(
        out, source_url="https://amp.pages.dev/", max_leads=3, min_risk_score=10.0
    )
    assert len(leads) == 3
    assert all(x.method == "crawl_outbound_link" for x in leads)


def test_enqueue_crawl_leads_respects_depth_and_persists_provenance(db):
    parent = intake.ingest(db, "https://amp.pages.dev/", source="crtsh", method="ct_log").candidate
    out = _make_output(
        links=[
            ExtractedLink(
                url="https://operator-asli.com/daftar", text="Daftar Slot", is_external=True
            )
        ],
        risk_score=25.0,
    )
    st = Settings(crawl_lead_max_depth=1, crawl_lead_max_per_page=5)

    # depth 0 -> boleh enqueue depth 1
    created = enqueue_crawl_leads(db, parent, out, current_depth=0, settings=st, commit=True)
    assert created == ["operator-asli.com"]

    child = db.scalar(select(Candidate).where(Candidate.host == "operator-asli.com"))
    assert child is not None
    obs = db.scalar(select(Observation).where(Observation.candidate_id == child.id))
    assert obs.source == "crawl_lead" and obs.method == "crawl_outbound_cta"
    assert obs.raw_ref == "https://amp.pages.dev/"
    job = db.scalar(select(Job).where(Job.dedup_key == f"analyze:{child.id}"))
    assert job is not None and job.payload == {"candidate_id": child.id, "depth": 1}

    # depth 1 (>= max_depth) -> berhenti, tidak enqueue lagi
    out2 = _make_output(
        url="https://operator-asli.com/daftar",
        final_url="https://operator-asli.com/daftar",
        links=[
            ExtractedLink(url="https://depth2-stop.com/daftar", text="Daftar", is_external=True)
        ],
        risk_score=50.0,
    )
    assert enqueue_crawl_leads(db, child, out2, current_depth=1, settings=st, commit=True) == []
    assert db.scalar(select(Candidate).where(Candidate.host == "depth2-stop.com")) is None


def test_enqueue_infra_leads_strict_guards(db):
    # 1. High-risk operator -> ekspansi TLS SAN non-CDN & simpan provenance
    parent = intake.ingest(
        db, "https://cipit88in.com/", source="crawl_lead", method="crawl_redirect"
    ).candidate
    out = _make_output(
        url="https://cipit88in.com/", final_url="https://cipit88in.com/", risk_score=80.0
    )
    out.infra_edges = [
        InfraEdgeRecord(
            src_type=NodeType.DOMAIN,
            src_value="cipit88in.com",
            dst_type=NodeType.CERTIFICATE,
            dst_value="sha256:abc",
            edge_type=EdgeType.HAS_CERT,
            source="tls",
        ),
        InfraEdgeRecord(
            src_type=NodeType.DOMAIN,
            src_value="mirror88.com",
            dst_type=NodeType.CERTIFICATE,
            dst_value="sha256:abc",
            edge_type=EdgeType.HAS_CERT,
            source="tls",
        ),
        InfraEdgeRecord(
            src_type=NodeType.DOMAIN,
            src_value="korban.ac.id",
            dst_type=NodeType.CERTIFICATE,
            dst_value="sha256:abc",
            edge_type=EdgeType.HAS_CERT,
            source="tls",
        ),
    ]
    st = Settings(infra_lead_min_risk_score=50.0, infra_lead_max_per_candidate=5)
    created = enqueue_infra_leads(db, parent, out, current_depth=0, settings=st, commit=True)
    assert created == ["mirror88.com"]  # korban.ac.id dilewati oleh guard domain publik

    # 2. Risk rendah -> tidak ekspansi
    low = intake.ingest(db, "https://lowrisk.com/", source="manual", method="api").candidate
    out_low = _make_output(
        url="https://lowrisk.com/", final_url="https://lowrisk.com/", risk_score=20.0
    )
    out_low.infra_edges = out.infra_edges
    assert enqueue_infra_leads(db, low, out_low, current_depth=0, settings=st, commit=True) == []

    # 3. Domain institusi yang disusupi (.ac.id) -> tidak ekspansi
    edu = intake.ingest(db, "https://kampus.ac.id/", source="manual", method="api").candidate
    out_edu = _make_output(
        url="https://kampus.ac.id/", final_url="https://kampus.ac.id/", risk_score=90.0
    )
    out_edu.infra_edges = out.infra_edges
    assert enqueue_infra_leads(db, edu, out_edu, current_depth=0, settings=st, commit=True) == []


def test_extract_leads_detects_image_alt_and_aria_label_cta():
    from app.crawler.parser import parse_html

    html = """
    <html><body>
      <a href="https://operator-img.com/reg"><img src="/btn.png" alt="Daftar Slot Gacor"></a>
      <a href="https://operator-aria.com/login" aria-label="Login Member"></a>
    </body></html>
    """
    parsed = parse_html(html, "https://amp.pages.dev/")
    out = _make_output(links=parsed.links, risk_score=5.0, suspected_operator=True)
    leads = extract_crawl_leads(out, source_url="https://amp.pages.dev/", max_leads=10)
    hosts = [x.host for x in leads]
    assert "operator-img.com" in hosts
    assert "operator-aria.com" in hosts


def test_infra_leads_use_persisted_graph_to_find_mirrors(db):
    """Regresi: graf satu-halaman tidak bisa menemukan mirror yang sudah diketahui DB.

    Skenario nyata: kandidat A (operator) sudah dianalisis lebih dulu dan edge-nya tersimpan
    di `infra_edge`. Kandidat B kemudian dianalisis dan berbagi IP yang sama. Edge halaman B
    saja hanya berisi `B -> IP`, sehingga ekspansi dari satu halaman selalu kosong. Dengan
    graf persisten, `B -> IP <- A` menautkan A sebagai lead domain serumpun.
    """
    from app.infra.graph import persist_edges

    # Halaman A sudah tercatat di DB: A -> IP -> ASN.
    persist_edges(
        db,
        [
            InfraEdgeRecord(
                src_type=NodeType.DOMAIN,
                src_value="operator-a.xyz",
                dst_type=NodeType.IP,
                dst_value="203.0.113.9",
                edge_type=EdgeType.RESOLVES_TO,
                source="dns",
            ),
            InfraEdgeRecord(
                src_type=NodeType.IP,
                src_value="203.0.113.9",
                dst_type=NodeType.ASN,
                dst_value="AS137409",
                edge_type=EdgeType.BELONGS_TO_ASN,
                source="asn",
            ),
        ],
        commit=True,
    )

    # Kandidat B baru: edge halaman ini hanya menyebut IP yang sama.
    parent_b = intake.ingest(db, "https://mirror-b.xyz/", source="crtsh", method="ct_log").candidate
    out_b = _make_output(
        url="https://mirror-b.xyz/", final_url="https://mirror-b.xyz/", risk_score=80.0
    )
    out_b.infra_edges = [
        InfraEdgeRecord(
            src_type=NodeType.DOMAIN,
            src_value="mirror-b.xyz",
            dst_type=NodeType.IP,
            dst_value="203.0.113.9",
            edge_type=EdgeType.RESOLVES_TO,
            source="dns",
        )
    ]

    st = Settings(infra_lead_min_risk_score=50.0, infra_lead_max_per_candidate=5)
    created = enqueue_infra_leads(db, parent_b, out_b, current_depth=0, settings=st, commit=True)

    # Tanpa graf persisten, `created` akan kosong (lihat audit P0 #2).
    assert "operator-a.xyz" in created
    mirror_id = db.scalar(select(Candidate.id).where(Candidate.host == "operator-a.xyz"))
    obs = db.scalar(select(Observation).where(Observation.candidate_id == mirror_id))
    assert obs is not None and obs.source == "infra_expansion"
