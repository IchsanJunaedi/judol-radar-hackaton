"""Adapter Search API resmi (opsional — hanya API sah berkuota, tanpa scraping SERP)."""

import re
from urllib.parse import unquote, urlparse

import httpx

from app.core.config import Settings, get_settings
from app.discovery.base import (
    ConfidenceLevel,
    DiscoveryRecord,
    DiscoveryResult,
    DiscoverySource,
    FetchStatus,
    utcnow,
)
from app.discovery.sources.http_helpers import (
    error_result_from_response,
    make_http_client,
    parse_int_header,
    safe_json,
)

BRAVE_WEB_SEARCH_URL = "https://api.search.brave.com/res/v1/web/search"
GOOGLE_CSE_URL = "https://www.googleapis.com/customsearch/v1"
CONTEXT_DEV_SEARCH_URL = "https://api.context.dev/v1/web/search"

_SOCIAL_HOSTS = {
    "x.com",
    "www.x.com",
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "web.facebook.com",
    "instagram.com",
    "www.instagram.com",
    "tiktok.com",
    "www.tiktok.com",
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "t.me",
    "telegram.me",
    "threads.net",
    "www.threads.net",
}
_URL_OR_DOMAIN_RE = re.compile(
    r"(?:https?://)?([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]{1,63})+\.[a-z]{2,24}|[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:com|net|org|fun|site|online|vip|xyz|cc|io|co|id|me|win|top|club|live|link|store|icu|app|biz|pro|info|bet|casino|games|slots|gg|pw|tk|ml|ga|cf|gq|click|space|world|today|tech|uno|wtf|lol|ink|asia|lat|bond|sbs|cfd|cam|mom|rest|shop|buzz|pics|monster|quest|beauty|hair|makeup|skin|cyou|work|fit|life|one|plus|zone|team|group|center|email|news|media|tv|fm|to|vc|ws|su|ru|de|uk|jp|kr|sg|my|th|vn|ph|in|br|mx|es|fr|it|nl|pl|se|no|fi|dk|ch|at|be|cz|hu|ro|bg|hr|si|sk|lt|lv|ee|ie|pt|gr|tr|il|ae|sa|za|ng|ke|gh|eg|ma|dz|tn|au|nz|ca|us))(?:/[^\s<>\"')\]\u2026\u3010\u3011]*)?",
    re.IGNORECASE,
)


def _extract_context_targets(url: str, title: str, description: str) -> list[str]:
    """Ambil target URL langsung atau ekstrak domain eksternal jika hasil berasal dari sosmed."""
    host = (urlparse(url).hostname or "").lower()
    if host and host not in _SOCIAL_HOSTS:
        return [url]
    targets: list[str] = []
    for text in (unquote(url), title, description):
        if not text:
            continue
        for match in _URL_OR_DOMAIN_RE.finditer(text):
            candidate = match.group(0).rstrip(".,;:!?…】")
            chost = (urlparse(candidate if "://" in candidate else f"https://{candidate}").hostname or "").lower()
            if not chost or chost in _SOCIAL_HOSTS or chost == "t.co":
                continue
            targets.append(candidate if "://" in candidate else f"https://{candidate}")
    return targets


class BraveSearchSource(DiscoverySource):
    name = "brave_search"
    method = "search_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = True
    description = "Brave Web Search API (opsional, hanya API sah; tanpa scraping SERP)"
    default_rate_per_minute = 20.0
    default_daily_quota = 60  # konservatif untuk kuota gratis/terbatas

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._settings.brave_search_api_key.get_secret_value().strip())

    def discover(self, query: str | None = None, *, limit: int = 20) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="BRAVE_SEARCH_API_KEY is not configured",
            )
        q = (query or "").strip()
        if not q:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                error="query required for brave_search",
            )

        count = max(1, min(limit, 20))
        params: dict[str, str | int] = {"q": q, "count": count}
        headers = {
            "X-Subscription-Token": self._settings.brave_search_api_key.get_secret_value().strip()
        }
        raw_ref = f"brave_search:q={q}"

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.get(BRAVE_WEB_SEARCH_URL, params=params, headers=headers)
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="Brave Search request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"Brave Search network error: {type(e).__name__}",
            )
        finally:
            if close_after:
                client.close()

        if resp.status_code != 200:
            return error_result_from_response(
                source=self.name, method=self.method, response=resp, raw_ref=raw_ref
            )

        data, err = safe_json(resp)
        if err or not isinstance(data, dict):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error=err or "Brave Search response is not a JSON object",
            )

        results = (data.get("web") or {}).get("results") or []
        if not isinstance(results, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error="Brave Search response missing web.results list",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []
        for idx, item in enumerate(results, start=1):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url or url.lower() in seen:
                continue
            seen.add(url.lower())
            records.append(
                DiscoveryRecord(
                    raw_target=url,
                    source=self.name,
                    method=self.method,
                    observed_at=now,
                    raw_ref=f"{raw_ref}#rank={idx}",
                    fetch_status=FetchStatus.OK.value,
                    confidence=self.confidence.value,
                    metadata={"rank": idx, "title": item.get("title")},
                )
            )
            if len(records) >= count:
                break

        quota_remaining = parse_int_header(resp.headers, "X-RateLimit-Remaining")
        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK if records else FetchStatus.EMPTY,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
            quota_remaining=quota_remaining,
        )


class GoogleCseSource(DiscoverySource):
    name = "google_cse"
    method = "search_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = True
    description = "Google Custom Search JSON API (~100 query/hari gratis; tanpa scraping SERP)"
    default_rate_per_minute = 10.0
    default_daily_quota = 100

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def is_configured(self) -> bool:
        return bool(
            self._settings.google_cse_api_key.get_secret_value().strip()
            and self._settings.google_cse_cx.strip()
        )

    def discover(self, query: str | None = None, *, limit: int = 10) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="GOOGLE_CSE_API_KEY and GOOGLE_CSE_CX are not configured",
            )
        q = (query or "").strip()
        if not q:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                error="query required for google_cse",
            )

        num = max(1, min(limit, 10))
        # Jangan sertakan API key di raw_ref!
        raw_ref = f"google_cse:q={q}"
        params: dict[str, str | int] = {
            "key": self._settings.google_cse_api_key.get_secret_value().strip(),
            "cx": self._settings.google_cse_cx.strip(),
            "q": q,
            "num": num,
        }

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.get(GOOGLE_CSE_URL, params=params)
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="Google CSE request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"Google CSE network error: {type(e).__name__}",
            )
        finally:
            if close_after:
                client.close()

        if resp.status_code != 200:
            return error_result_from_response(
                source=self.name, method=self.method, response=resp, raw_ref=raw_ref
            )

        data, err = safe_json(resp)
        if err or not isinstance(data, dict):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error=err or "Google CSE response is not a JSON object",
            )

        items = data.get("items") or []
        if not isinstance(items, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error="Google CSE response 'items' is not a list",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []
        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            link = str(item.get("link") or "").strip()
            if not link or link.lower() in seen:
                continue
            seen.add(link.lower())
            records.append(
                DiscoveryRecord(
                    raw_target=link,
                    source=self.name,
                    method=self.method,
                    observed_at=now,
                    raw_ref=f"{raw_ref}#rank={idx}",
                    fetch_status=FetchStatus.OK.value,
                    confidence=self.confidence.value,
                    metadata={"rank": idx, "title": item.get("title")},
                )
            )
            if len(records) >= num:
                break

        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK if records else FetchStatus.EMPTY,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
        )


class SearxngSource(DiscoverySource):
    name = "searxng"
    method = "search_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = False
    description = "SearXNG self-hosted metasearch (JSON API, gratis tanpa API key)"
    default_rate_per_minute = 10.0  # konservatif agar engine hulu tidak memblokir IP
    default_daily_quota = 500

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._settings.searxng_base_url.strip())

    def discover(self, query: str | None = None, *, limit: int = 20) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="SEARXNG_BASE_URL is not configured",
            )
        q = (query or "").strip()
        if not q:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                error="query required for searxng",
            )

        base = self._settings.searxng_base_url.strip().rstrip("/")
        endpoint = f"{base}/search"
        raw_ref = f"searxng:q={q}"
        num = max(1, min(limit, 50))

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.get(endpoint, params={"q": q, "format": "json"})
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="SearXNG request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"SearXNG network error: {type(e).__name__}",
            )
        finally:
            if close_after:
                client.close()

        if resp.status_code != 200:
            return error_result_from_response(
                source=self.name, method=self.method, response=resp, raw_ref=raw_ref
            )

        data, err = safe_json(resp)
        if err or not isinstance(data, dict):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error=err or "SearXNG response is not a JSON object",
            )

        items = data.get("results") or []
        if not isinstance(items, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error="SearXNG response 'results' is not a list",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []
        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            link = str(item.get("url") or "").strip()
            if not link or link.lower() in seen:
                continue
            seen.add(link.lower())
            records.append(
                DiscoveryRecord(
                    raw_target=link,
                    source=self.name,
                    method=self.method,
                    observed_at=now,
                    raw_ref=f"{raw_ref}#rank={idx}",
                    fetch_status=FetchStatus.OK.value,
                    confidence=self.confidence.value,
                    metadata={
                        "rank": idx,
                        "title": item.get("title"),
                        "engine": item.get("engine"),
                    },
                )
            )
            if len(records) >= num:
                break

        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK if records else FetchStatus.EMPTY,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
        )


class ContextDevSearchSource(DiscoverySource):
    name = "context_dev"
    method = "search_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = True
    description = "Context.dev Web Search API (default diarahkan ke pencarian X site:x.com)"
    default_rate_per_minute = 20.0
    default_daily_quota = 100

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._settings.context_dev_api_key.get_secret_value().strip())

    def discover(self, query: str | None = None, *, limit: int = 20) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="CONTEXT_DEV_API_KEY is not configured",
            )

        q = (query or "").strip() or 'site:x.com "link gacor" OR "link cuan" OR "slot gacor"'
        count = max(1, min(limit, self._settings.discovery_max_limit, 100))
        raw_ref = f"context_dev:q={q}"
        headers = {
            "Authorization": f"Bearer {self._settings.context_dev_api_key.get_secret_value().strip()}",
            "Content-Type": "application/json",
            "User-Agent": "judol-radar/1.0",
        }

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.post(CONTEXT_DEV_SEARCH_URL, json={"query": q}, headers=headers)
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.ERROR,
                raw_ref=raw_ref,
                error=f"Context.dev request failed: {type(e).__name__}: {e}",
            )
        finally:
            if close_after:
                client.close()

        if resp.status_code != 200:
            return error_result_from_response(
                source=self.name, method=self.method, response=resp, raw_ref=raw_ref
            )

        data, err = safe_json(resp)
        if err or not isinstance(data, dict):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error=err or "Context.dev response is not a JSON object",
            )

        results = data.get("results") or []
        if not isinstance(results, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error="Context.dev response missing results list",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []
        for idx, item in enumerate(results, start=1):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            desc = str(item.get("description") or "").strip()
            if not url:
                continue
            for target in _extract_context_targets(url, title, desc):
                if target.lower() in seen:
                    continue
                seen.add(target.lower())
                records.append(
                    DiscoveryRecord(
                        raw_target=target,
                        source=self.name,
                        method=self.method,
                        observed_at=now,
                        raw_ref=url if target != url else f"{raw_ref}#rank={idx}",
                        fetch_status=FetchStatus.OK.value,
                        confidence=self.confidence.value,
                        metadata={"rank": idx, "title": title, "result_url": url},
                    )
                )
                if len(records) >= count:
                    break
            if len(records) >= count:
                break

        credits_rem = (data.get("key_metadata") or {}).get("credits_remaining")
        quota_remaining = credits_rem if isinstance(credits_rem, int) else None
        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK if records else FetchStatus.EMPTY,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
            quota_remaining=quota_remaining,
        )
