"""Expansion Controller: ekspansi graf infrastruktur terbatas (depth, fan-out, budget, skip-list).

Skip-list CDN & shared hosting mencegah ledakan graf palsu (Cloudflare, Fastly, Akamai, AWS,
Google, Azure, nameserver publik bersama, dan sertifikat multi-tenant).
"""

from collections import deque
from dataclasses import dataclass, field

from app.core.config import Settings, get_settings
from app.core.normalize import InvalidTarget, normalize
from app.discovery.base import ConfidenceLevel, DiscoveryRecord, FetchStatus
from app.infra.graph import INFRA_LEAD_DISCLAIMER, InfraGraph, NodeKey, NodeType

# ASN CDN & shared hosting/cloud besar yang tidak layak dipakai sebagai pivot kepemilikan.
DEFAULT_SHARED_ASNS: frozenset[str] = frozenset(
    {
        "AS13335",  # Cloudflare
        "AS209242",  # Cloudflare London
        "AS54113",  # Fastly
        "AS20940",  # Akamai
        "AS16625",  # Akamai
        "AS16509",  # Amazon AWS / CloudFront
        "AS14618",  # Amazon AWS
        "AS15169",  # Google
        "AS396982",  # Google Cloud
        "AS19527",  # Google
        "AS8075",  # Microsoft Azure
        "AS14061",  # DigitalOcean
        "AS16276",  # OVH
        "AS24940",  # Hetzner
        "AS200325",  # BunnyCDN
        "AS30148",  # Sucuri
        "AS19551",  # Imperva / Incapsula
        "AS132892",  # Cloudflare
    }
)

# Suffix / pola nameserver DNS & hosting bersama.
DEFAULT_SHARED_NS_PATTERNS: tuple[str, ...] = (
    ".ns.cloudflare.com",
    ".cloudflare.com",
    ".domaincontrol.com",
    ".dns-parking.com",
    ".registrar-servers.com",
    ".googledomains.com",
    ".azure-dns.com",
    ".azure-dns.net",
    ".azure-dns.org",
    ".azure-dns.info",
    ".vercel-dns.com",
    ".netlify.com",
    ".bunny.net",
    ".hostinger.com",
    ".wixdns.net",
    ".wordpress.com",
    ".digitalocean.com",
    ".linode.com",
    ".awsdns-",
)


@dataclass(frozen=True)
class ExpansionLead:
    domain: str
    depth: int
    pivot_type: str
    pivot_value: str
    parent_domain: str
    reason: str


@dataclass(frozen=True)
class SkippedInfraNode:
    node_type: str
    node_value: str
    reason: str


@dataclass
class ExpansionResult:
    seeds: list[str]
    leads: list[ExpansionLead] = field(default_factory=list)
    skipped_nodes: list[SkippedInfraNode] = field(default_factory=list)
    stats: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=lambda: [INFRA_LEAD_DISCLAIMER])

    def to_discovery_records(self) -> list[DiscoveryRecord]:
        return [
            DiscoveryRecord(
                raw_target=lead.domain,
                source="infra_expansion",
                method="infra_graph_lead",
                raw_ref=f"{lead.parent_domain}->{lead.pivot_type}:{lead.pivot_value}",
                fetch_status=FetchStatus.OK.value,
                confidence=ConfidenceLevel.LEAD.value,
                metadata={
                    "depth": lead.depth,
                    "pivot_type": lead.pivot_type,
                    "pivot_value": lead.pivot_value,
                    "parent_domain": lead.parent_domain,
                    "reason": lead.reason,
                },
            )
            for lead in self.leads
        ]


def _registrable(domain: str) -> str:
    try:
        return normalize(domain).registrable_domain
    except InvalidTarget:
        return domain


def is_shared_nameserver(
    ns: str, *, patterns: tuple[str, ...] = DEFAULT_SHARED_NS_PATTERNS
) -> bool:
    low = ns.strip().rstrip(".").lower()
    return any(p in low for p in patterns)


def check_skip_infra_node(
    graph: InfraGraph,
    node_type: str,
    node_value: str,
    *,
    shared_asns: frozenset[str] = DEFAULT_SHARED_ASNS,
    shared_ns_patterns: tuple[str, ...] = DEFAULT_SHARED_NS_PATTERNS,
    max_cert_san_fanout: int = 20,
) -> tuple[bool, str | None]:
    """Periksa apakah node infrastruktur termasuk CDN/shared hosting dan harus dilewati."""
    if node_type == NodeType.ASN.value:
        asn_up = node_value.strip().upper()
        if asn_up in shared_asns:
            return True, f"CDN/shared-hosting ASN ({asn_up})"
        return False, None

    if node_type == NodeType.IP.value:
        for asn in graph.asns_for_ip(node_value):
            if asn.upper() in shared_asns:
                return True, f"IP belongs to CDN/shared-hosting ASN ({asn.upper()})"
        return False, None

    if node_type == NodeType.NAMESERVER.value:
        if is_shared_nameserver(node_value, patterns=shared_ns_patterns):
            return True, f"shared DNS/hosting nameserver ({node_value})"
        return False, None

    if node_type == NodeType.CERTIFICATE.value:
        doms = graph.domains_for_infra_node(NodeType.CERTIFICATE, node_value)
        distinct_regs = {_registrable(d) for d in doms}
        if len(distinct_regs) > max_cert_san_fanout:
            return (
                True,
                f"multi-tenant/shared certificate ({len(distinct_regs)} registrable domains "
                f"> max {max_cert_san_fanout})",
            )
        return False, None

    return False, None


class ExpansionController:
    """Kontroler ekspansi BFS graf infrastruktur dengan batas depth, fan-out, budget, skip-list."""

    def __init__(
        self,
        *,
        max_depth: int | None = None,
        max_fanout: int | None = None,
        budget: int | None = None,
        max_cert_san_fanout: int | None = None,
        skip_shared_infra: bool = True,
        shared_asns: frozenset[str] = DEFAULT_SHARED_ASNS,
        shared_ns_patterns: tuple[str, ...] = DEFAULT_SHARED_NS_PATTERNS,
        settings: Settings | None = None,
    ) -> None:
        st = settings or get_settings()
        self.max_depth = st.infra_expansion_max_depth if max_depth is None else max_depth
        self.max_fanout = st.infra_expansion_max_fanout if max_fanout is None else max_fanout
        self.budget = st.infra_expansion_budget if budget is None else budget
        self.max_cert_san_fanout = (
            st.infra_max_cert_san_fanout if max_cert_san_fanout is None else max_cert_san_fanout
        )
        self.skip_shared_infra = skip_shared_infra
        self.shared_asns = shared_asns
        self.shared_ns_patterns = shared_ns_patterns

    def expand(self, graph: InfraGraph, seed_domains: list[str]) -> ExpansionResult:
        """Lakukan ekspansi terkontrol dari seed domain pada InfraGraph."""
        norm_seeds: list[str] = []
        for s in seed_domains:
            try:
                h = normalize(s).host
            except InvalidTarget:
                continue
            if h not in norm_seeds:
                norm_seeds.append(h)

        visited_domains: set[str] = set(norm_seeds)
        visited_pivots: set[NodeKey] = set()
        skipped_map: dict[NodeKey, SkippedInfraNode] = {}
        leads: list[ExpansionLead] = []
        fanout_capped = 0
        budget_capped = 0

        queue: deque[tuple[str, int]] = deque((d, 0) for d in norm_seeds)

        while queue and len(leads) < self.budget:
            cur_domain, depth = queue.popleft()
            if depth >= self.max_depth:
                continue

            for nbr in graph.neighbors_undirected(NodeType.DOMAIN, cur_domain):
                if len(leads) >= self.budget:
                    budget_capped += 1
                    break

                nbr_type, nbr_val = nbr

                # Domain -> Domain langsung (subdomain / cname / redirect)
                if nbr_type == NodeType.DOMAIN.value:
                    if nbr_val in visited_domains:
                        continue
                    visited_domains.add(nbr_val)
                    leads.append(
                        ExpansionLead(
                            domain=nbr_val,
                            depth=depth + 1,
                            pivot_type="direct_domain",
                            pivot_value=cur_domain,
                            parent_domain=cur_domain,
                            reason="direct domain link (subdomain/CNAME/redirect)",
                        )
                    )
                    queue.append((nbr_val, depth + 1))
                    continue

                if nbr_type not in (
                    NodeType.IP.value,
                    NodeType.NAMESERVER.value,
                    NodeType.CERTIFICATE.value,
                ):
                    continue

                if nbr in visited_pivots:
                    continue
                visited_pivots.add(nbr)

                if self.skip_shared_infra:
                    should_skip, reason = check_skip_infra_node(
                        graph,
                        nbr_type,
                        nbr_val,
                        shared_asns=self.shared_asns,
                        shared_ns_patterns=self.shared_ns_patterns,
                        max_cert_san_fanout=self.max_cert_san_fanout,
                    )
                    if should_skip:
                        skipped_map[nbr] = SkippedInfraNode(
                            node_type=nbr_type,
                            node_value=nbr_val,
                            reason=reason or "shared infrastructure",
                        )
                        continue

                candidates = [
                    d
                    for d in graph.domains_for_infra_node(nbr_type, nbr_val)
                    if d not in visited_domains
                ]
                if len(candidates) > self.max_fanout:
                    fanout_capped += len(candidates) - self.max_fanout
                    candidates = candidates[: self.max_fanout]

                for cand in candidates:
                    if len(leads) >= self.budget:
                        budget_capped += 1
                        break
                    visited_domains.add(cand)
                    leads.append(
                        ExpansionLead(
                            domain=cand,
                            depth=depth + 1,
                            pivot_type=nbr_type,
                            pivot_value=nbr_val,
                            parent_domain=cur_domain,
                            reason=f"shared {nbr_type} ({nbr_val})",
                        )
                    )
                    queue.append((cand, depth + 1))

        return ExpansionResult(
            seeds=norm_seeds,
            leads=leads,
            skipped_nodes=list(skipped_map.values()),
            stats={
                "seeds": len(norm_seeds),
                "leads_discovered": len(leads),
                "skipped_shared_nodes": len(skipped_map),
                "fanout_capped": fanout_capped,
                "budget_capped": budget_capped,
            },
        )
