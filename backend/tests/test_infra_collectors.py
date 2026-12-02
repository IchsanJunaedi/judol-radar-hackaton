"""Unit & mock tests untuk Stage 4A: DNS, ASN (Cymru), RDAP, TLS/SAN, dan Subdomain."""

import hashlib

import httpx

from app.discovery.sources.crtsh import CrtShSource
from app.infra.asn_collector import collect_asn
from app.infra.dns_collector import collect_dns
from app.infra.rdap_collector import collect_rdap
from app.infra.subdomains import collect_subdomains
from app.infra.tls_collector import TlsReport, collect_tls


def test_collect_dns_separates_public_and_non_public_and_falls_back_for_ns():
    table = {
        ("app.slot88.example.com", "A"): ["93.184.216.34", "10.0.0.5"],
        ("app.slot88.example.com", "AAAA"): ["2606:2800:220:1:248:1893:25c8:1946", "::1"],
        ("app.slot88.example.com", "CNAME"): ["edge.slot88.example.com."],
        ("example.com", "NS"): ["ns1.custom-dns.net.", "ns2.custom-dns.net."],
        ("example.com", "MX"): ["mail.example.com."],
    }

    rep = collect_dns(
        "https://app.slot88.example.com/login",
        query_fn=lambda d, t: table.get((d, t), []),
    )
    assert rep.fetch_status == "ok"
    assert rep.a == ["93.184.216.34"]
    assert rep.aaaa == ["2606:2800:220:1:248:1893:25c8:1946"]
    assert rep.non_public_ips == ["10.0.0.5", "::1"]
    assert rep.cname == ["edge.slot88.example.com"]
    assert rep.ns == ["ns1.custom-dns.net", "ns2.custom-dns.net"]
    assert rep.mx == ["mail.example.com"]


def test_collect_asn_cymru_ipv4_ipv6_and_ssrf_block():
    # IP non-publik ditolak
    blocked = collect_asn("127.0.0.1")
    assert blocked.fetch_status == "ssrf_blocked" and blocked.asn is None

    txt_map = {
        "34.216.184.93.origin.asn.cymru.com": [
            "15133 | 93.184.216.0/24 | US | ripe | 2008-06-02"
        ],
        "AS15133.asn.cymru.com": ["15133 | US | arin | 2007-03-19 | EDGECAST, US"],
    }
    rep = collect_asn("93.184.216.34", txt_query_fn=lambda q: txt_map.get(q, []))
    assert rep.fetch_status == "ok"
    assert rep.asn == "AS15133"
    assert rep.prefix == "93.184.216.0/24"
    assert rep.country == "US"
    assert rep.as_name == "EDGECAST, US"


def test_collect_rdap_parses_metadata_and_handles_errors():
    fixture = {
        "ldhName": "example.com",
        "status": ["client transfer prohibited"],
        "nameservers": [{"ldhName": "NS1.CUSTOM-DNS.NET."}, {"ldhName": "ns2.custom-dns.net"}],
        "events": [
            {"eventAction": "registration", "eventDate": "2026-01-15T00:00:00Z"},
            {"eventAction": "expiration", "eventDate": "2027-01-15T00:00:00Z"},
        ],
        "entities": [
            {
                "roles": ["registrar"],
                "vcardArray": ["vcard", [["fn", {}, "text", "Example Registrar Inc."]]],
            }
        ],
    }

    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=fixture))
    ) as client:
        rep = collect_rdap(
            "sub.example.com",
            client=client,
            resolver=lambda h, p: ["93.184.216.34"],
        )

    assert rep.fetch_status == "ok"
    assert rep.registrable_domain == "example.com"
    assert rep.registrar == "Example Registrar Inc."
    assert rep.nameservers == ["ns1.custom-dns.net", "ns2.custom-dns.net"]
    assert rep.registered_at == "2026-01-15T00:00:00Z"

    # SSRF redirect dari server RDAP jahat wajib diblokir
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(302, headers={"Location": "http://169.254.169.254/meta"})
        )
    ) as client:
        blocked = collect_rdap(
            "example.com", client=client, resolver=lambda h, p: ["93.184.216.34"]
        )
    assert blocked.fetch_status == "ssrf_blocked"


def test_collect_tls_pins_public_ip_extracts_sans_and_blocks_private():
    blocked = collect_tls("http://corp.example.com/", resolver=lambda h, p: ["192.168.1.10"])
    assert blocked.fetch_status == "ssrf_blocked"

    fake_der = b"fake-certificate-der-bytes"
    expected_fp = hashlib.sha256(fake_der).hexdigest()
    captured: list[tuple[str, int, str]] = []

    def fake_tls_fetch(ip: str, port: int, sni: str, timeout: float):
        captured.append((ip, port, sni))
        cert = {
            "subject": ((("commonName", "slot1.example.com"),),),
            "issuer": (
                (("organizationName", "Let's Encrypt"),),
                (("commonName", "R10"),),
            ),
            "notBefore": "Jan  1 00:00:00 2026 GMT",
            "notAfter": "Apr  1 00:00:00 2026 GMT",
            "subjectAltName": (
                ("DNS", "*.slot1.example.com"),
                ("DNS", "slot1.example.com"),
                ("DNS", "mirror2.example.org"),
            ),
        }
        return cert, fake_der

    rep = collect_tls(
        "https://slot1.example.com/",
        resolver=lambda h, p: ["93.184.216.34"],
        tls_fetch_fn=fake_tls_fetch,
    )
    assert rep.fetch_status == "ok"
    assert captured == [("93.184.216.34", 443, "slot1.example.com")]
    assert rep.sha256_fingerprint == expected_fp
    assert rep.issuer_org == "Let's Encrypt"
    assert rep.san_domains == ["slot1.example.com", "mirror2.example.org"]


def test_collect_subdomains_combines_crtsh_and_tls_san():
    crt_fixture = [
        {"id": 1, "name_value": "*.login.example.com\napi.example.com\nexample.com"},
    ]
    tls_rep = TlsReport(
        host="example.com",
        san_domains=["promo.example.com", "other-brand.example.net"],
    )
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json=crt_fixture))
    ) as client:
        crt = CrtShSource(client=client)
        rep = collect_subdomains("www.example.com", crtsh_source=crt, tls_report=tls_rep)

    assert rep.fetch_status == "ok"
    assert rep.subdomains == ["promo.example.com", "login.example.com", "api.example.com"]
    assert rep.cross_domain_san_leads == ["other-brand.example.net"]
