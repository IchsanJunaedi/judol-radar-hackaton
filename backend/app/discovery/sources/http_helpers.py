"""Helper HTTP bersama untuk adapter discovery: timeout, header UA, 429/kuota, sanitasi error."""

from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.discovery.base import DiscoveryResult, FetchStatus, utcnow


def make_http_client(settings: Settings | None = None) -> httpx.Client:
    st = settings or get_settings()
    return httpx.Client(
        timeout=httpx.Timeout(st.discovery_http_timeout_seconds),
        headers={"User-Agent": st.discovery_user_agent, "Accept": "application/json"},
        follow_redirects=False,
    )


def parse_retry_after(value: str | None, default: float = 60.0) -> float:
    if not value:
        return default
    raw = value.strip()
    try:
        return max(1.0, float(raw))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        delta = (dt - utcnow()).total_seconds()
        return max(1.0, delta)
    except (TypeError, ValueError):
        return default


def parse_int_header(headers: httpx.Headers, name: str) -> int | None:
    raw = headers.get(name)
    if raw is None:
        return None
    try:
        return int(raw.strip().split(",")[0])
    except ValueError:
        return None


def error_result_from_response(
    *,
    source: str,
    method: str,
    response: httpx.Response,
    raw_ref: str | None = None,
    quota_keywords: tuple[str, ...] = ("quota", "limit exceeded", "daily", "credit", "payment"),
) -> DiscoveryResult:
    """Konversi respons HTTP non-2xx menjadi DiscoveryResult yang aman tanpa membocorkan secret."""
    status = response.status_code
    body_snippet = (response.text or "")[:300].lower()

    if status == 429:
        retry_after = parse_retry_after(response.headers.get("Retry-After"), default=60.0)
        return DiscoveryResult(
            source=source,
            method=method,
            fetch_status=FetchStatus.RATE_LIMITED,
            raw_ref=raw_ref,
            error=f"HTTP 429 rate limited by {source}",
            retry_after_seconds=retry_after,
        )

    if status == 402 or (status == 403 and any(k in body_snippet for k in quota_keywords)):
        return DiscoveryResult(
            source=source,
            method=method,
            fetch_status=FetchStatus.QUOTA_EXHAUSTED,
            raw_ref=raw_ref,
            error=f"HTTP {status} quota exhausted on {source}",
            quota_remaining=0,
        )

    return DiscoveryResult(
        source=source,
        method=method,
        fetch_status=FetchStatus.HTTP_ERROR,
        raw_ref=raw_ref,
        error=f"HTTP {status} from {source}",
    )


def safe_json(response: httpx.Response) -> tuple[Any, str | None]:
    try:
        return response.json(), None
    except ValueError as e:
        return None, f"invalid JSON: {e}"
