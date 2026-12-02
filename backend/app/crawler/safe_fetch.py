"""safe_fetch: HTTP fetch dengan proteksi SSRF, DNS rebinding, batas ukuran, dan validasi redirect.

Alur keamanan wajib:
1. Validasi scheme (http/https), port (default 80/443), tolak userinfo & karakter kontrol.
2. Resolve DNS (A/AAAA) -> tolak jika ADA SATU SAJA IP non-publik (loopback, private, link-local,
   metadata 169.254.169.254, multicast, reserved, CGNAT, IPv4-mapped/6to4/Teredo IPv6).
3. Konek langsung ke IP tervalidasi (pinned IP) dengan header Host + TLS sni_hostname asli
   untuk mencegah DNS rebinding.
4. Validasi ulang dari langkah 1 untuk setiap hop redirect (maks N), dan batasi ukuran respons
   secara streaming.
"""

import ipaddress
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

from app.core.config import Settings, get_settings

ResolverFn = Callable[[str, int], list[str]]

_REDIRECT_STATUSES = {301, 302, 303, 307, 308}
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")
_CTRL_OR_SPACE_RE = re.compile(r"[\x00-\x1f\x7f\s]")

# Explicit cloud metadata & special blocked addresses (tambahan di atas is_global)
_EXPLICIT_BLOCKED_NETS = (
    ipaddress.ip_network("169.254.169.254/32"),  # AWS/GCP/Azure IMDS
    ipaddress.ip_network("100.64.0.0/10"),  # CGNAT / Alibaba IMDS 100.100.100.200
    ipaddress.ip_network("fd00:ec2::254/128"),  # AWS IPv6 IMDS
)


class SafeFetchError(ValueError):
    pass


class SSRFBlockedError(SafeFetchError):
    def __init__(self, reason: str, *, url: str, blocked_ip: str | None = None) -> None:
        super().__init__(f"SSRF blocked ({reason}): {url}")
        self.reason = reason
        self.url = url
        self.blocked_ip = blocked_ip


class DNSResolutionError(SafeFetchError):
    def __init__(self, reason: str, *, url: str) -> None:
        super().__init__(f"DNS resolution failed ({reason}): {url}")
        self.reason = reason
        self.url = url


class ResponseTooLargeError(SafeFetchError):
    def __init__(self, max_bytes: int, *, url: str) -> None:
        super().__init__(f"response exceeded max_bytes={max_bytes}: {url}")
        self.max_bytes = max_bytes
        self.url = url


class TooManyRedirectsError(SafeFetchError):
    def __init__(self, max_redirects: int, *, url: str, chain: list["RedirectHop"]) -> None:
        super().__init__(f"exceeded max_redirects={max_redirects}: {url}")
        self.max_redirects = max_redirects
        self.url = url
        self.redirect_chain = chain


@dataclass(frozen=True)
class RedirectHop:
    url: str
    status_code: int
    location: str
    resolved_ip: str


@dataclass(frozen=True)
class ValidatedTarget:
    url: str
    scheme: str
    host: str  # IDNA ASCII lowercase
    port: int
    path_and_query: str
    resolved_ip: str
    all_ips: tuple[str, ...]


@dataclass
class SafeFetchResponse:
    url: str
    final_url: str
    status_code: int
    headers: dict[str, str]
    body: bytes
    content_type: str | None
    resolved_ip: str
    redirect_chain: list[RedirectHop] = field(default_factory=list)


def is_public_ip(ip_str: str) -> bool:
    """Return True hanya jika alamat IP adalah alamat publik global yang sah."""
    try:
        ip = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False

    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_ip(str(ip.ipv4_mapped))
        if ip.sixtofour is not None:
            return is_public_ip(str(ip.sixtofour))
        if ip.teredo is not None:
            server_ip, client_ip = ip.teredo
            return is_public_ip(str(server_ip)) and is_public_ip(str(client_ip))

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    ):
        return False

    return all(ip not in net for net in _EXPLICIT_BLOCKED_NETS)


def default_resolver(host: str, port: int) -> list[str]:
    """Resolve A/AAAA via OS resolver dan kembalikan daftar IP unik terurut."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise DNSResolutionError(str(e), url=host) from e
    seen: set[str] = set()
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip = str(sockaddr[0]).split("%")[0]  # buang zone-id IPv6 bila ada
        if ip not in seen:
            seen.add(ip)
            ips.append(ip)
    return ips


def validate_url_and_resolve(
    url: str,
    *,
    allowed_ports: tuple[int, ...] = (80, 443),
    resolver: ResolverFn | None = None,
) -> ValidatedTarget:
    """Validasi URL dan semua IP hasil resolusi DNS. Dipakai oleh safe_fetch dan Playwright."""
    if not isinstance(url, str) or not url.strip():
        raise SSRFBlockedError("empty URL", url=str(url))
    raw = url.strip()
    if _CTRL_OR_SPACE_RE.search(raw):
        raise SSRFBlockedError("whitespace or control chars in URL", url=raw)

    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as e:
        raise SSRFBlockedError(f"unparseable URL: {e}", url=raw) from e

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise SSRFBlockedError(f"disallowed scheme '{scheme}'", url=raw)
    if parts.username is not None or parts.password is not None:
        raise SSRFBlockedError("userinfo in URL is not allowed", url=raw)
    if not parts.hostname:
        raise SSRFBlockedError("missing host", url=raw)

    eff_port = port if port is not None else (443 if scheme == "https" else 80)
    if eff_port not in allowed_ports:
        raise SSRFBlockedError(f"disallowed port {eff_port}", url=raw)

    raw_host = parts.hostname.strip(".").lower()
    if raw_host == "localhost" or any(raw_host.endswith(sfx) for sfx in _BLOCKED_HOST_SUFFIXES):
        raise SSRFBlockedError(f"blocked hostname '{raw_host}'", url=raw)

    # Cek jika literal IP
    is_literal_ip = False
    try:
        ipaddress.ip_address(raw_host)
        is_literal_ip = True
    except ValueError:
        pass

    if is_literal_ip:
        if not is_public_ip(raw_host):
            raise SSRFBlockedError("non-public IP literal", url=raw, blocked_ip=raw_host)
        host = raw_host
        ips = [raw_host]
    else:
        try:
            host = raw_host.encode("idna").decode("ascii")
        except UnicodeError as e:
            raise SSRFBlockedError("invalid IDNA hostname", url=raw) from e
        resolve_fn = resolver or default_resolver
        try:
            ips = resolve_fn(host, eff_port)
        except DNSResolutionError:
            raise
        except Exception as e:
            raise DNSResolutionError(str(e), url=raw) from e
        if not ips:
            raise DNSResolutionError("DNS returned no addresses", url=raw)
        # Wajib: tolak jika ADA SATU SAJA IP non-publik (cegah multi-A bypass)
        for ip in ips:
            if not is_public_ip(ip):
                raise SSRFBlockedError(f"resolved to non-public IP {ip}", url=raw, blocked_ip=ip)

    path = parts.path or "/"
    path_and_query = f"{path}?{parts.query}" if parts.query else path
    canonical_host = f"[{host}]" if ":" in host else host
    default_port = 443 if scheme == "https" else 80
    netloc = canonical_host if eff_port == default_port else f"{canonical_host}:{eff_port}"
    canonical_url = f"{scheme}://{netloc}{path_and_query}"

    return ValidatedTarget(
        url=canonical_url,
        scheme=scheme,
        host=host,
        port=eff_port,
        path_and_query=path_and_query,
        resolved_ip=ips[0],
        all_ips=tuple(ips),
    )


def build_pinned_request_url(target: ValidatedTarget) -> tuple[str, str]:
    """Bangun URL dengan IP tervalidasi (anti DNS rebinding) dan nilai header Host asli."""
    ip_host = f"[{target.resolved_ip}]" if ":" in target.resolved_ip else target.resolved_ip
    default_port = 443 if target.scheme == "https" else 80
    ip_netloc = ip_host if target.port == default_port else f"{ip_host}:{target.port}"
    orig_host = f"[{target.host}]" if ":" in target.host else target.host
    host_header = orig_host if target.port == default_port else f"{orig_host}:{target.port}"
    return f"{target.scheme}://{ip_netloc}{target.path_and_query}", host_header


def safe_fetch(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    timeout: float | None = None,
    max_bytes: int | None = None,
    max_redirects: int | None = None,
    allowed_ports: tuple[int, ...] | None = None,
    resolver: ResolverFn | None = None,
    client: httpx.Client | None = None,
    settings: Settings | None = None,
) -> SafeFetchResponse:
    """Ambil URL dengan validasi SSRF, pin IP anti DNS-rebinding, redirect guard, & size cap."""
    st = settings or get_settings()
    eff_timeout = timeout if timeout is not None else st.crawler_timeout_seconds
    eff_max_bytes = max_bytes if max_bytes is not None else st.crawler_max_response_bytes
    eff_max_redirects = max_redirects if max_redirects is not None else st.crawler_max_redirects
    eff_ports = allowed_ports if allowed_ports is not None else st.crawler_allowed_ports

    base_headers = {"User-Agent": st.crawler_user_agent}
    if headers:
        base_headers.update(headers)

    close_after = client is None
    http_client = client or httpx.Client(
        timeout=httpx.Timeout(eff_timeout),
        follow_redirects=False,
    )

    current_url = url
    current_method = method.upper()
    redirect_chain: list[RedirectHop] = []

    try:
        while True:
            target = validate_url_and_resolve(
                current_url, allowed_ports=eff_ports, resolver=resolver
            )
            pinned_url, host_header = build_pinned_request_url(target)
            req_headers = {**base_headers, "Host": host_header}
            extensions = {"sni_hostname": target.host} if target.scheme == "https" else {}

            with http_client.stream(
                current_method,
                pinned_url,
                headers=req_headers,
                extensions=extensions,
            ) as resp:
                status = resp.status_code
                location = resp.headers.get("location")

                if status in _REDIRECT_STATUSES and location:
                    next_url = urljoin(target.url, location.strip())
                    redirect_chain.append(
                        RedirectHop(
                            url=target.url,
                            status_code=status,
                            location=next_url,
                            resolved_ip=target.resolved_ip,
                        )
                    )
                    if len(redirect_chain) > eff_max_redirects:
                        raise TooManyRedirectsError(
                            eff_max_redirects, url=url, chain=redirect_chain
                        )
                    if status == 303 or (status in (301, 302) and current_method == "POST"):
                        current_method = "GET"
                    current_url = next_url
                    continue

                # Cek Content-Length lebih awal sebelum baca body.
                # Parse dulu ke variabel: jangan letakkan raise di dalam blok try yang
                # menangkap ValueError — ResponseTooLargeError sendiri turunan ValueError.
                content_len_hdr = resp.headers.get("content-length")
                if content_len_hdr:
                    try:
                        declared_len = int(content_len_hdr.strip())
                    except ValueError:
                        declared_len = None
                    if declared_len is not None and declared_len > eff_max_bytes:
                        raise ResponseTooLargeError(eff_max_bytes, url=target.url)

                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > eff_max_bytes:
                        raise ResponseTooLargeError(eff_max_bytes, url=target.url)
                    chunks.append(chunk)

                body = b"".join(chunks)
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return SafeFetchResponse(
                    url=url,
                    final_url=target.url,
                    status_code=status,
                    headers=resp_headers,
                    body=body,
                    content_type=resp_headers.get("content-type"),
                    resolved_ip=target.resolved_ip,
                    redirect_chain=redirect_chain,
                )
    finally:
        if close_after:
            http_client.close()
