"""Unit test safe_fetch: private IP, IPv6/mapped, metadata, DNS rebinding, redirect, size."""

import httpx
import pytest

from app.crawler.safe_fetch import (
    DNSResolutionError,
    ResponseTooLargeError,
    SSRFBlockedError,
    TooManyRedirectsError,
    is_public_ip,
    safe_fetch,
    validate_url_and_resolve,
)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "127.255.255.254",
        "10.0.0.1",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.1",
        "169.254.169.254",  # AWS/GCP/Azure cloud metadata
        "169.254.0.1",
        "100.64.0.1",  # CGNAT
        "100.100.100.200",  # Alibaba metadata
        "0.0.0.0",
        "224.0.0.1",  # multicast
        "240.0.0.1",  # reserved
        "::1",
        "::",
        "fc00::1",
        "fd00:ec2::254",  # AWS IPv6 metadata
        "fe80::1",
        "ff02::1",
        "::ffff:127.0.0.1",  # IPv4-mapped loopback
        "::ffff:10.0.0.5",  # IPv4-mapped private
        "::ffff:169.254.169.254",  # IPv4-mapped metadata
        "2002:7f00:0001::1",  # 6to4 loopback
        "not-an-ip",
    ],
)
def test_is_public_ip_rejects_non_public(ip: str):
    assert is_public_ip(ip) is False


@pytest.mark.parametrize(
    "ip",
    ["93.184.216.34", "1.1.1.1", "8.8.8.8", "2606:2800:220:1:248:1893:25c8:1946"],
)
def test_is_public_ip_accepts_global_public(ip: str):
    assert is_public_ip(ip) is True


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "file:///etc/passwd",
        "ftp://example.com/a",
        "gopher://127.0.0.1:70/",
        "javascript:alert(1)",
        "http://user:pass@example.com/",
        "http://example.com:8080/",
        "https://example.com:8443/",
        "http://localhost/",
        "http://sub.localhost/",
        "http://metadata.google.internal/",
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://example.com/\r\nInjected: 1",
    ],
)
def test_validate_url_blocks_ssrf_schemes_ports_hosts_and_literals(bad_url: str):
    with pytest.raises(SSRFBlockedError):
        validate_url_and_resolve(bad_url, resolver=lambda h, p: ["93.184.216.34"])


def test_validate_rejects_mixed_public_and_private_dns_records():
    # Penyerang mengembalikan 1 IP publik + 1 IP internal sekaligus
    with pytest.raises(SSRFBlockedError) as exc:
        validate_url_and_resolve(
            "https://dual.example.com/",
            resolver=lambda h, p: ["93.184.216.34", "10.0.0.5"],
        )
    assert exc.value.blocked_ip == "10.0.0.5"


def test_validate_raises_dns_error_when_empty():
    with pytest.raises(DNSResolutionError):
        validate_url_and_resolve("https://nxdomain.example.com/", resolver=lambda h, p: [])


def test_safe_fetch_pins_ip_preserves_host_and_sni_against_dns_rebinding():
    """DNS rebinding: resolver berubah jadi 127.0.0.1 pada panggilan kedua,
    tapi safe_fetch hanya resolve 1x per hop dan konek langsung ke IP tervalidasi."""
    dns_calls = 0

    def rebinding_resolver(host: str, port: int) -> list[str]:
        nonlocal dns_calls
        dns_calls += 1
        if dns_calls == 1:
            return ["93.184.216.34"]
        return ["127.0.0.1"]  # rebinding ke loopback bila ada lookup kedua!

    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        return httpx.Response(200, text="<html>ok</html>", headers={"content-type": "text/html"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        resp = safe_fetch(
            "https://rebind.example.com/promo?a=1",
            resolver=rebinding_resolver,
            client=client,
        )

    assert dns_calls == 1
    assert resp.status_code == 200
    assert resp.resolved_ip == "93.184.216.34"
    assert resp.final_url == "https://rebind.example.com/promo?a=1"
    req = seen_requests[0]
    # Koneksi TCP menuju IP tervalidasi, bukan hostname mentah
    assert req.url.host == "93.184.216.34"
    assert req.headers["host"] == "rebind.example.com"
    assert req.extensions.get("sni_hostname") == "rebind.example.com"


def test_safe_fetch_blocks_redirect_to_internal_or_metadata():
    """Redirect dari domain publik ke IP internal/metadata wajib diblokir di hop redirect."""
    dns_map = {
        "public.example.com": ["93.184.216.34"],
        "evil-internal.example.com": ["169.254.169.254"],
    }

    def handler_literal(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
        )

    with httpx.Client(transport=httpx.MockTransport(handler_literal)) as client:
        with pytest.raises(SSRFBlockedError) as exc:
            safe_fetch(
                "https://public.example.com/start",
                resolver=lambda h, p: dns_map[h],
                client=client,
            )
        assert exc.value.blocked_ip == "169.254.169.254"

    def handler_dns_redirect(request: httpx.Request) -> httpx.Response:
        return httpx.Response(301, headers={"Location": "http://evil-internal.example.com/secret"})

    with httpx.Client(transport=httpx.MockTransport(handler_dns_redirect)) as client:
        with pytest.raises(SSRFBlockedError) as exc2:
            safe_fetch(
                "https://public.example.com/start",
                resolver=lambda h, p: dns_map[h],
                client=client,
            )
        assert exc2.value.blocked_ip == "169.254.169.254"


def test_safe_fetch_tracks_redirect_chain_and_enforces_max_redirects():
    dns_map = {
        "hop1.example.com": ["93.184.216.34"],
        "hop2.example.com": ["93.184.216.35"],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers["host"]
        if host == "hop1.example.com":
            return httpx.Response(302, headers={"Location": "https://hop2.example.com/final"})
        return httpx.Response(200, text="landed")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        resp = safe_fetch(
            "https://hop1.example.com/",
            resolver=lambda h, p: dns_map[h],
            client=client,
        )
    assert resp.final_url == "https://hop2.example.com/final"
    assert len(resp.redirect_chain) == 1
    assert resp.redirect_chain[0].status_code == 302
    assert resp.redirect_chain[0].resolved_ip == "93.184.216.34"

    # Loop redirect tak terbatas harus berhenti di max_redirects
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(302, headers={"Location": "https://hop1.example.com/loop"})
        )
    ) as client:
        with pytest.raises(TooManyRedirectsError) as exc:
            safe_fetch(
                "https://hop1.example.com/loop",
                max_redirects=2,
                resolver=lambda h, p: ["93.184.216.34"],
                client=client,
            )
        assert len(exc.value.redirect_chain) == 3


def test_safe_fetch_enforces_streaming_size_cap():
    # Tanpa Content-Length atau body chunked yang melebihi batas
    with httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"A" * 500))
    ) as client:
        with pytest.raises(ResponseTooLargeError):
            safe_fetch(
                "https://big.example.com/",
                max_bytes=100,
                resolver=lambda h, p: ["93.184.216.34"],
                client=client,
            )


def test_safe_fetch_rejects_oversize_content_length_header():
    """Regresi: raise di dalam `try/except ValueError` membuat cap Content-Length mati total."""

    def handler(_: httpx.Request) -> httpx.Response:
        # Body kecil, tetapi header mengaku besar (respons chunked/streaming dianggap besar).
        return httpx.Response(200, headers={"Content-Length": "999999999"}, content=b"x" * 10)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ResponseTooLargeError) as exc:
            safe_fetch(
                "https://big.example.com/",
                max_bytes=1000,
                resolver=lambda h, p: ["93.184.216.34"],
                client=client,
            )
        assert exc.value.max_bytes == 1000


def test_safe_fetch_ignores_malformed_content_length():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Length": "not-a-number"}, content=b"ok")

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        resp = safe_fetch(
            "https://ok.example.com/",
            max_bytes=1000,
            resolver=lambda h, p: ["93.184.216.34"],
            client=client,
        )
    assert resp.body == b"ok"
