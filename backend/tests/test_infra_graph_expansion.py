"""Unit tests untuk Stage 4B (InfraGraph NetworkX) dan Stage 4C (ExpansionController)."""

from app.infra.asn_collector import AsnReport
from app.infra.dns_collector import DnsReport
from app.infra.expansion import ExpansionController
from app.infra.graph import (
    INFRA_LEAD_DISCLAIMER,
    EdgeType,
    InfraEdgeRecord,
    InfraGraph,
    InfraProfile,
    NodeType,
    edges_from_profile,
)
from app.infra.rdap_collector import RdapReport
from app.infra.subdomains import SubdomainLeadReport
from app.infra.tls_collector import TlsReport


def _add(
    g: InfraGraph,
    st: NodeType,
    sv: str,
    dt: NodeType,
    dv: str,
    et: EdgeType,
) -> None:
    g.add_edge(
        InfraEdgeRecord(
            src_type=st,
            src_value=sv,
            dst_type=dt,
            dst_value=dv,
            edge_type=et,
            source="test",
        )
    )


def test_edges_from_profile_and_networkx_related_domains():
    p1 = InfraProfile(
        host="alpha.example.com",
        dns=DnsReport(
            host="alpha.example.com",
            registrable_domain="example.com",
            a=["198.51.100.10"],
            ns=["ns1.private-ops.net"],
        ),
        asns=[AsnReport(ip="198.51.100.10", asn="AS64512", as_name="PRIVATE-OPS")],
        rdap=RdapReport(registrable_domain="example.com", nameservers=["ns1.private-ops.net"]),
        tls=TlsReport(
            host="alpha.example.com",
            sha256_fingerprint="certfp111",
            san_domains=["alpha.example.com", "beta.example.org"],
        ),
        subdomains=SubdomainLeadReport(
            registrable_domain="example.com",
            subdomains=["login.example.com"],
        ),
    )
    p2 = InfraProfile(
        host="gamma.example.net",
        dns=DnsReport(
            host="gamma.example.net",
            registrable_domain="example.net",
            a=["198.51.100.10"],  # berbagi IP yang sama dengan alpha
            ns=["ns1.private-ops.net"],  # berbagi NS yang sama
        ),
    )

    graph = InfraGraph()
    graph.add_edges(edges_from_profile(p1))
    graph.add_edges(edges_from_profile(p2))

    summary = graph.summary()
    assert summary["total_edges"] >= 7
    assert summary["nodes_by_type"]["domain"] >= 4

    related = graph.related_domains("alpha.example.com")
    rel_map = {r.domain: r for r in related}
    assert "gamma.example.net" in rel_map
    assert ("ip", "198.51.100.10") in rel_map["gamma.example.net"].shared_nodes
    assert ("nameserver", "ns1.private-ops.net") in rel_map["gamma.example.net"].shared_nodes
    assert "beta.example.org" in rel_map  # via shared TLS cert SAN
    assert rel_map["gamma.example.net"].note == INFRA_LEAD_DISCLAIMER


def test_expansion_controller_skips_cdn_shared_ns_and_multitenant_certs():
    g = InfraGraph()

    # 1. Seed domain di atas Cloudflare IP (AS13335) + Cloudflare NS -> HARUS DILEWATI
    _add(g, NodeType.DOMAIN, "seed.example.com", NodeType.IP, "104.21.10.1", EdgeType.RESOLVES_TO)
    _add(g, NodeType.IP, "104.21.10.1", NodeType.ASN, "AS13335", EdgeType.BELONGS_TO_ASN)
    _add(
        g,
        NodeType.DOMAIN,
        "unrelated-cf-site.org",
        NodeType.IP,
        "104.21.10.1",
        EdgeType.RESOLVES_TO,
    )
    _add(
        g,
        NodeType.DOMAIN,
        "seed.example.com",
        NodeType.NAMESERVER,
        "anna.ns.cloudflare.com",
        EdgeType.USES_NS,
    )
    _add(
        g,
        NodeType.DOMAIN,
        "unrelated-ns-site.org",
        NodeType.NAMESERVER,
        "anna.ns.cloudflare.com",
        EdgeType.USES_NS,
    )

    # 2. Sertifikat multi-tenant (5 domain berbeda, threshold=3) -> HARUS DILEWATI
    _add(
        g,
        NodeType.DOMAIN,
        "seed.example.com",
        NodeType.CERTIFICATE,
        "huge-shared-cert",
        EdgeType.HAS_CERT,
    )
    for idx in range(5):
        _add(
            g,
            NodeType.CERTIFICATE,
            "huge-shared-cert",
            NodeType.DOMAIN,
            f"tenant{idx}.sharedhost{idx}.org",
            EdgeType.CERT_SAN_DOMAIN,
        )

    # 3. IP dedicated non-CDN (AS64512) -> BOLEH DIEKSPANSI sebagai lead
    _add(g, NodeType.DOMAIN, "seed.example.com", NodeType.IP, "198.51.100.99", EdgeType.RESOLVES_TO)
    _add(g, NodeType.IP, "198.51.100.99", NodeType.ASN, "AS64512", EdgeType.BELONGS_TO_ASN)
    _add(
        g,
        NodeType.DOMAIN,
        "mirror-lead.example.xyz",
        NodeType.IP,
        "198.51.100.99",
        EdgeType.RESOLVES_TO,
    )

    ctrl = ExpansionController(max_depth=2, max_fanout=10, budget=50, max_cert_san_fanout=3)
    res = ctrl.expand(g, ["seed.example.com"])

    discovered = [lead.domain for lead in res.leads]
    assert discovered == ["mirror-lead.example.xyz"]
    assert "unrelated-cf-site.org" not in discovered
    assert "unrelated-ns-site.org" not in discovered
    assert res.stats["skipped_shared_nodes"] == 3

    # Konversi ke DiscoveryRecord ber-provenance
    recs = res.to_discovery_records()
    assert len(recs) == 1
    assert recs[0].source == "infra_expansion"
    assert recs[0].method == "infra_graph_lead"
    assert "198.51.100.99" in (recs[0].raw_ref or "")


def test_expansion_controller_enforces_depth_fanout_and_budget():
    g = InfraGraph()

    # Depth 0 -> IP1 -> 6 domain (depth 1)
    _add(g, NodeType.DOMAIN, "d0.example.com", NodeType.IP, "198.51.100.1", EdgeType.RESOLVES_TO)
    for i in range(6):
        _add(
            g,
            NodeType.DOMAIN,
            f"d1-{i}.example.org",
            NodeType.IP,
            "198.51.100.1",
            EdgeType.RESOLVES_TO,
        )

    # Depth 1 (d1-0) -> IP2 -> depth 2 domain
    _add(g, NodeType.DOMAIN, "d1-0.example.org", NodeType.IP, "198.51.100.2", EdgeType.RESOLVES_TO)
    _add(
        g,
        NodeType.DOMAIN,
        "d2-deep.example.net",
        NodeType.IP,
        "198.51.100.2",
        EdgeType.RESOLVES_TO,
    )

    # Batas depth=1 dan fanout=3
    ctrl1 = ExpansionController(max_depth=1, max_fanout=3, budget=20)
    res1 = ctrl1.expand(g, ["d0.example.com"])
    assert len(res1.leads) == 3
    assert res1.stats["fanout_capped"] == 3
    assert all(lead.depth == 1 for lead in res1.leads)
    assert "d2-deep.example.net" not in {lead.domain for lead in res1.leads}

    # Batas budget=2
    ctrl2 = ExpansionController(max_depth=2, max_fanout=10, budget=2)
    res2 = ctrl2.expand(g, ["d0.example.com"])
    assert len(res2.leads) == 2
    assert res2.stats["budget_capped"] >= 1


def test_related_domains_skips_shared_dns_noise_but_keeps_real_siblings():
    """Regresi P1 #11: reviewer tidak boleh dibanjiri domain yang hanya berbagi DNS parking."""
    from app.infra.graph import EdgeType, InfraEdgeRecord, InfraGraph, NodeType

    g = InfraGraph()
    for i in range(30):
        g.add_edge(
            InfraEdgeRecord(
                NodeType.DOMAIN,
                f"site{i}.com",
                NodeType.NAMESERVER,
                "ns1.dns-parking.com",
                EdgeType.USES_NS,
                "dns",
            )
        )
    g.add_edge(
        InfraEdgeRecord(
            NodeType.DOMAIN,
            "kandidat.xyz",
            NodeType.NAMESERVER,
            "ns1.dns-parking.com",
            EdgeType.USES_NS,
            "dns",
        )
    )
    g.add_edge(
        InfraEdgeRecord(
            NodeType.DOMAIN,
            "kandidat.xyz",
            NodeType.NAMESERVER,
            "ns1.private-registrar.net",
            EdgeType.USES_NS,
            "dns",
        )
    )
    g.add_edge(
        InfraEdgeRecord(
            NodeType.DOMAIN,
            "mirror-nyata.xyz",
            NodeType.NAMESERVER,
            "ns1.private-registrar.net",
            EdgeType.USES_NS,
            "dns",
        )
    )

    domains = [r.domain for r in g.related_domains("kandidat.xyz")]
    assert domains == ["mirror-nyata.xyz"]
