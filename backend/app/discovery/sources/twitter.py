"""Adapter opsional X/Twitter via twitterapi.io (hanya aktif bila TWITTERAPI_IO_KEY diisi)."""

import re
from typing import Any
from urllib.parse import urlsplit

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
    safe_json,
)

TWITTERAPI_SEARCH_URL = "https://api.twitterapi.io/twitter/tweet/advanced_search"
_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
_SKIP_X_HOSTS = frozenset(
    {"t.co", "twitter.com", "www.twitter.com", "x.com", "www.x.com", "pic.twitter.com"}
)


def _extract_external_urls(tweet: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        if not raw:
            return
        u = raw.strip().rstrip(".,);]")
        if not u.lower().startswith(("http://", "https://")):
            return
        host = (urlsplit(u).hostname or "").lower()
        if not host or host in _SKIP_X_HOSTS or host.endswith(".twimg.com"):
            return
        key = u.lower()
        if key not in seen:
            seen.add(key)
            urls.append(u)

    entities = tweet.get("entities") or {}
    if isinstance(entities, dict):
        for item in entities.get("urls") or []:
            if isinstance(item, dict):
                _add(item.get("expanded_url") or item.get("url"))

    author = tweet.get("author") or {}
    if isinstance(author, dict):
        a_ent = author.get("entities") or {}
        if isinstance(a_ent, dict):
            url_obj = a_ent.get("url") or {}
            if isinstance(url_obj, dict):
                for item in url_obj.get("urls") or []:
                    if isinstance(item, dict):
                        _add(item.get("expanded_url") or item.get("url"))

    for m in _URL_RE.findall(str(tweet.get("text") or "")):
        _add(m)
    return urls


class TwitterApiIoSource(DiscoverySource):
    name = "twitter_x"
    method = "social_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = True
    description = (
        "X/Twitter search via twitterapi.io (opsional, perlu TWITTERAPI_IO_KEY, kuota ketat)"
    )
    default_rate_per_minute = 6.0
    default_daily_quota = 20

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._settings.twitterapi_io_key.get_secret_value().strip())

    def discover(self, query: str | None = None, *, limit: int = 20) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="TWITTERAPI_IO_KEY is not configured",
            )
        q = (query or "").strip() or '"slot gacor" OR "link alternatif" (daftar OR login)'
        raw_ref = f"twitter_x:q={q}"
        headers = {"X-API-Key": self._settings.twitterapi_io_key.get_secret_value().strip()}
        params = {"query": q, "queryType": "Latest"}

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.get(TWITTERAPI_SEARCH_URL, params=params, headers=headers)
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="twitterapi.io request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"twitterapi.io network error: {type(e).__name__}",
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
                error=err or "twitterapi.io response is not a JSON object",
            )

        tweets = data.get("tweets") or []
        if not isinstance(tweets, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error="twitterapi.io response 'tweets' is not a list",
            )

        now = utcnow()
        cap = max(1, min(limit, 50))
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []
        for tw in tweets:
            if not isinstance(tw, dict):
                continue
            author = tw.get("author") or {}
            uname = str(author.get("userName") or "") if isinstance(author, dict) else ""
            tweet_url = str(tw.get("url") or "")
            tweet_id = str(tw.get("id") or "")
            for ext_url in _extract_external_urls(tw):
                if ext_url.lower() in seen:
                    continue
                seen.add(ext_url.lower())
                records.append(
                    DiscoveryRecord(
                        raw_target=ext_url,
                        source=self.name,
                        method=self.method,
                        observed_at=now,
                        raw_ref=tweet_url or f"https://x.com/{uname}/status/{tweet_id}",
                        fetch_status=FetchStatus.OK.value,
                        confidence=self.confidence.value,
                        metadata={
                            "author_username": uname,
                            "tweet_id": tweet_id,
                            "tweet_url": tweet_url,
                        },
                    )
                )
                if len(records) >= cap:
                    break
            if len(records) >= cap:
                break

        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK if records else FetchStatus.EMPTY,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
        )
