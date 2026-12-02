"""Graf infrastruktur in-memory berbasis NetworkX dari relasi infra_edge.

Aturan domain #3: Kesamaan IP/ASN/NS/cert = petunjuk investigasi (lead), BUKAN kesimpulan
kepemilikan atau status judol.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import networkx as nx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.normalize import InvalidTarget, normalize
from app.db.models import InfraEdge
from app.infra.asn_collector import AsnReport
from app.infra.dns_collector import DnsReport
from app.infra.rdap_collector import RdapReport
from app.infra.subdomains import SubdomainLeadReport
from app.infra.tls_collector import TlsReport

INFRA_LEAD_DISCLAIMER = (
    "Kesamaan infrastruktur adalah petunjuk investigasi, bukan kesimpulan kepemilikan "
    "atau status judol."
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class NodeType(StrEnum):
    DOMAIN = "domain"
    IP = "ip"
    ASN = "asn"
    NAMESERVER = "nameserver"
    CERTIFICATE = "certificate"


class EdgeType(StrEnum):
    RESOLVES_TO = "resolves_to"
    BELONGS_TO_ASN = "belongs_to_asn"
    USES_NS = "uses_ns"
    HAS_CERT = "has_cert"
    CERT_SAN_DOMAIN = "cert_san_domain"
    CNAME_TO = "cname_to"
    SUBDOMAIN_OF = "subdomain_of"
    REDIRECTS_TO = "redirects_to"


NodeKey = tuple[str, str]


@dataclass(frozen=True)
class InfraEdgeRecord:
    src_type: NodeType
    src_value: str
    dst_type: NodeType
    dst_value: str
    edge_type: EdgeType
    source: str
    raw_ref: str | None = None
    observed_at: datetime = field(default_factory=_utcnow)


@dataclass
class InfraProfile:
    host: str
    dns: DnsReport | None = None
    asns: list[AsnReport] = field(default_factory=list)
    rdap: RdapReport | None = None
    tls: TlsReport | None = None
    subdomains: SubdomainLeadReport | None = None
    redirect_targets: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RelatedDomainLead:
    domain: str
    shared_nodes: tuple[NodeKey, ...]
    note: str = INFRA_LEAD_DISCLAIMER


def _norm_host(raw: str) -> str | None:
    try:
        return normalize(raw).host
    except InvalidTarget:
        return None


def edges_from_profile(profile: InfraProfile) -> list[InfraEdgeRecord]:
    """Konversi hasil kolektor (DNS, ASN, RDAP, TLS, Subdomain, Redirect) ke InfraEdgeRecord."""
    edges: list[InfraEdgeRecord] = []
    seen: set[tuple[str, str, str, str, str]] = set()
    host = _norm_host(profile.host) or profile.host.strip().lower()

    def _emit(
        st: NodeType,
        sv: str,
        dt: NodeType,
        dv: str,
        et: EdgeType,
        source: str,
        raw_ref: str | None = None,
        ts: datetime | None = None,
    ) -> None:
        sv_c = sv.strip().lower() if st != NodeType.ASN else sv.strip().upper()
        dv_c = dv.strip().lower() if dt != NodeType.ASN else dv.strip().upper()
        if not sv_c or not dv_c:
            return
        key = (st.value, sv_c, dt.value, dv_c, et.value)
        if key in seen:
            return
        seen.add(key)
        edges.append(
            InfraEdgeRecord(
                src_type=st,
                src_value=sv_c,
                dst_type=dt,
                dst_value=dv_c,
                edge_type=et,
                source=source,
                raw_ref=raw_ref,
                observed_at=ts or _utcnow(),
            )
        )

    if profile.dns is not None:
        d = profile.dns
        for ip in d.public_ips:
            _emit(
                NodeType.DOMAIN,
                host,
                NodeType.IP,
                ip,
                EdgeType.RESOLVES_TO,
                "dns",
                ts=d.observed_at,
            )
        for ns in d.ns:
            _emit(
                NodeType.DOMAIN,
                host,
                NodeType.NAMESERVER,
                ns,
                EdgeType.USES_NS,
                "dns",
                ts=d.observed_at,
            )
        for cn in d.cname:
            cn_host = _norm_host(cn)
            if cn_host and cn_host != host:
                _emit(
                    NodeType.DOMAIN,
                    host,
                    NodeType.DOMAIN,
                    cn_host,
                    EdgeType.CNAME_TO,
                    "dns",
                    ts=d.observed_at,
                )

    for asn_rep in profile.asns:
        if asn_rep.asn:
            _emit(
                NodeType.IP,
                asn_rep.ip,
                NodeType.ASN,
                asn_rep.asn,
                EdgeType.BELONGS_TO_ASN,
                asn_rep.source,
                raw_ref=asn_rep.raw_ref,
                ts=asn_rep.observed_at,
            )

    if profile.rdap is not None:
        r = profile.rdap
        for ns in r.nameservers:
            _emit(
                NodeType.DOMAIN,
                host,
                NodeType.NAMESERVER,
                ns,
                EdgeType.USES_NS,
                "rdap",
                raw_ref=r.raw_ref,
                ts=r.observed_at,
            )

    if profile.tls is not None and profile.tls.sha256_fingerprint:
        t = profile.tls
        fp = t.sha256_fingerprint
        _emit(
            NodeType.DOMAIN,
            host,
            NodeType.CERTIFICATE,
            fp,
            EdgeType.HAS_CERT,
            "tls",
            raw_ref=t.raw_ref,
            ts=t.observed_at,
        )
        for san in t.san_domains:
            san_host = _norm_host(san)
            if san_host:
                _emit(
                    NodeType.CERTIFICATE,
                    fp,
                    NodeType.DOMAIN,
                    san_host,
                    EdgeType.CERT_SAN_DOMAIN,
                    "tls_san",
                    raw_ref=t.raw_ref,
                    ts=t.observed_at,
                )

    if profile.subdomains is not None:
        s = profile.subdomains
        for sub in s.subdomains:
            sub_host = _norm_host(sub)
            if sub_host and sub_host != s.registrable_domain:
                _emit(
                    NodeType.DOMAIN,
                    sub_host,
                    NodeType.DOMAIN,
                    s.registrable_domain,
                    EdgeType.SUBDOMAIN_OF,
                    "subdomain_ct_san",
                    ts=s.observed_at,
                )

    for target_url in profile.redirect_targets:
        t_host = _norm_host(target_url)
        if t_host and t_host != host:
            _emit(
                NodeType.DOMAIN,
                host,
                NodeType.DOMAIN,
                t_host,
                EdgeType.REDIRECTS_TO,
                "crawler_redirect",
            )

    return edges


class InfraGraph:
    """Wrapper NetworkX DiGraph untuk relasi infrastruktur & pencarian domain terkait."""

    def __init__(self) -> None:
        self.g: nx.DiGraph = nx.DiGraph()

    def add_edge(self, rec: InfraEdgeRecord) -> None:
        src: NodeKey = (rec.src_type.value, rec.src_value)
        dst: NodeKey = (rec.dst_type.value, rec.dst_value)
        self.g.add_node(src, node_type=rec.src_type.value, value=rec.src_value)
        self.g.add_node(dst, node_type=rec.dst_type.value, value=rec.dst_value)
        self.g.add_edge(
            src,
            dst,
            edge_type=rec.edge_type.value,
            source=rec.source,
            raw_ref=rec.raw_ref,
            observed_at=rec.observed_at,
        )

    def add_edges(self, recs: list[InfraEdgeRecord]) -> None:
        for r in recs:
            self.add_edge(r)

    def neighbors_undirected(self, node_type: NodeType | str, value: str) -> list[NodeKey]:
        nt = node_type.value if isinstance(node_type, NodeType) else node_type
        key: NodeKey = (nt, value)
        if key not in self.g:
            return []
        nbrs = set(self.g.successors(key)) | set(self.g.predecessors(key))
        return sorted(nbrs)

    def domains_for_infra_node(self, node_type: NodeType | str, value: str) -> list[str]:
        """Daftar domain yang terhubung langsung ke node IP / NS / Certificate / ASN."""
        nt = node_type.value if isinstance(node_type, NodeType) else node_type
        key: NodeKey = (nt, value)
        if key not in self.g:
            return []
        domains: set[str] = set()
        if nt == NodeType.ASN.value:
            # ASN <- IP <- DOMAIN
            for ip_node in self.neighbors_undirected(nt, value):
                if ip_node[0] == NodeType.IP.value:
                    for dom_node in self.neighbors_undirected(ip_node[0], ip_node[1]):
                        if dom_node[0] == NodeType.DOMAIN.value:
                            domains.add(dom_node[1])
        else:
            for nbr in self.neighbors_undirected(nt, value):
                if nbr[0] == NodeType.DOMAIN.value:
                    domains.add(nbr[1])
        return sorted(domains)

    def asns_for_ip(self, ip: str) -> list[str]:
        key: NodeKey = (NodeType.IP.value, ip)
        if key not in self.g:
            return []
        return sorted(
            nbr[1]
            for nbr in self.neighbors_undirected(NodeType.IP, ip)
            if nbr[0] == NodeType.ASN.value
        )

    def related_domains(
        self,
        domain: str,
        *,
        skip_nodes: set[NodeKey] | None = None,
        shared_asns: frozenset[str] | None = None,
        shared_ns_patterns: tuple[str, ...] | None = None,
        max_cert_san_fanout: int | None = None,
    ) -> list[RelatedDomainLead]:
        """Temukan domain lain yang berbagi IP, NS, atau Certificate dengan domain target.

        Secara default memakai skip-list yang sama dengan `ExpansionController` (CDN/shared
        hosting/nameserver publik), agar reviewer tidak dibanjiri domain tak terkait yang
        hanya berbagi DNS parking (audit P1 #11). Impor lokal mencegah import cycle.
        """
        from app.infra.expansion import (
            DEFAULT_SHARED_ASNS,
            DEFAULT_SHARED_NS_PATTERNS,
            check_skip_infra_node,
        )

        norm = _norm_host(domain) or domain.strip().lower()
        start: NodeKey = (NodeType.DOMAIN.value, norm)
        if start not in self.g:
            return []

        skipped = skip_nodes or set()
        asns = DEFAULT_SHARED_ASNS if shared_asns is None else shared_asns
        ns_patterns = (
            DEFAULT_SHARED_NS_PATTERNS if shared_ns_patterns is None else shared_ns_patterns
        )
        cert_fanout = 20 if max_cert_san_fanout is None else max_cert_san_fanout
        shared_by_domain: dict[str, set[NodeKey]] = {}

        for pivot in self.neighbors_undirected(NodeType.DOMAIN, norm):
            if pivot in skipped:
                continue
            pivot_type, pivot_val = pivot
            if pivot_type in (
                NodeType.IP.value,
                NodeType.NAMESERVER.value,
                NodeType.CERTIFICATE.value,
            ):
                should_skip, _reason = check_skip_infra_node(
                    self,
                    pivot_type,
                    pivot_val,
                    shared_asns=asns,
                    shared_ns_patterns=ns_patterns,
                    max_cert_san_fanout=cert_fanout,
                )
                if should_skip:
                    continue
                for other_dom in self.domains_for_infra_node(pivot_type, pivot_val):
                    if other_dom != norm:
                        shared_by_domain.setdefault(other_dom, set()).add(pivot)
            elif pivot_type == NodeType.DOMAIN.value and pivot_val != norm:
                shared_by_domain.setdefault(pivot_val, set()).add(pivot)

        leads = [
            RelatedDomainLead(domain=d, shared_nodes=tuple(sorted(nodes)))
            for d, nodes in sorted(shared_by_domain.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ]
        return leads

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for _, data in self.g.nodes(data=True):
            nt = data.get("node_type", "unknown")
            counts[nt] = counts.get(nt, 0) + 1
        return {
            "total_nodes": self.g.number_of_nodes(),
            "total_edges": self.g.number_of_edges(),
            "nodes_by_type": counts,
            "connected_components": nx.number_weakly_connected_components(self.g)
            if self.g.number_of_nodes() > 0
            else 0,
        }

    @classmethod
    def from_db(cls, db: Session) -> "InfraGraph":
        graph = cls()
        for row in db.scalars(select(InfraEdge)):
            graph.add_edge(
                InfraEdgeRecord(
                    src_type=NodeType(row.src_type),
                    src_value=row.src_value,
                    dst_type=NodeType(row.dst_type),
                    dst_value=row.dst_value,
                    edge_type=EdgeType(row.edge_type),
                    source=row.source,
                    raw_ref=row.raw_ref,
                    observed_at=row.observed_at,
                )
            )
        return graph


def persist_edges(db: Session, recs: list[InfraEdgeRecord], *, commit: bool = True) -> int:
    """Simpan InfraEdgeRecord ke PostgreSQL secara idempoten (ON CONFLICT DO NOTHING)."""
    if not recs:
        return 0
    rows = [
        {
            "src_type": r.src_type.value,
            "src_value": r.src_value[:255],
            "dst_type": r.dst_type.value,
            "dst_value": r.dst_value[:255],
            "edge_type": r.edge_type.value,
            "source": r.source[:64],
            "raw_ref": r.raw_ref,
            "observed_at": r.observed_at,
        }
        for r in recs
    ]
    stmt = (
        pg_insert(InfraEdge)
        .values(rows)
        .on_conflict_do_nothing(
            index_elements=["src_type", "src_value", "dst_type", "dst_value", "edge_type"]
        )
        .returning(InfraEdge.id)
    )
    inserted = len(list(db.scalars(stmt)))
    if commit:
        db.commit()
    return inserted
