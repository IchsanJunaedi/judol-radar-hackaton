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
TWITTERAPI_USER_TWEETS_URL = "https://api.twitterapi.io/twitter/user/last_tweets"
_URL_RE = re.compile(r"https?://[^\s<>\"')]+", re.IGNORECASE)
_SKIP_X_HOSTS = frozenset(
    {"t.co", "twitter.com", "www.twitter.com", "x.com", "www.x.com", "pic.twitter.com"}
)


class _ServiceDiscontinued(Exception):
    """Hentikan seluruh pencarian jika layanan sudah ditutup permanen."""


def _check_discontinued(response: httpx.Response) -> None:
    if response.status_code == 410:
        data, _ = safe_json(response)
        if isinstance(data, dict) and data.get("code") == "service_discontinued":
            raise _ServiceDiscontinued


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


def _extract_tweets_list(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    tweets = data.get("tweets")
    if isinstance(tweets, list):
        return [t for t in tweets if isinstance(t, dict)]
    nested = data.get("data")
    if isinstance(nested, dict) and isinstance(nested.get("tweets"), list):
        return [t for t in nested["tweets"] if isinstance(t, dict)]
    return []


class TwitterApiIoSource(DiscoverySource):
    name = "twitter_x"
    method = "social_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = True
    description = (
        "X/Twitter search + user timeline via twitterapi.io "
        "(keyword: link gacor, link cuan, togel; kuota ketat)"
    )
    default_rate_per_minute = 6.0
    default_daily_quota = 30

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

    def _collect_from_tweets(
        self,
        tweets: list[dict[str, Any]],
        *,
        now: Any,
        seen_urls: set[str],
        records: list[DiscoveryRecord],
        cap: int,
        fallback_username: str = "",
    ) -> list[str]:
        """Ekstrak link eksternal dari tweet dan kembalikan username yang membawa link."""
        link_authors: list[str] = []
        for tw in tweets:
            author = tw.get("author") or {}
            uname = (
                str(author.get("userName") or "") if isinstance(author, dict) else ""
            ) or fallback_username
            tweet_url = str(tw.get("url") or "")
            tweet_id = str(tw.get("id") or "")
            ext_urls = _extract_external_urls(tw)
            if ext_urls and uname and uname not in link_authors:
                link_authors.append(uname)
            for ext_url in ext_urls:
                if ext_url.lower() in seen_urls:
                    continue
                seen_urls.add(ext_url.lower())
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
                    return link_authors
        return link_authors

    def _pull_user_timeline(
        self,
        client: httpx.Client,
        headers: dict[str, str],
        username: str,
        *,
        now: Any,
        seen_urls: set[str],
        records: list[DiscoveryRecord],
        cap: int,
    ) -> None:
        """Tarik post akun X via cursor pagination hingga batas halaman tercapai."""
        max_pages = self._settings.twitter_max_pages_per_user
        cursor = ""
        page = 0
        while len(records) < cap:
            if max_pages > 0 and page >= max_pages:
                break
            params: dict[str, str] = {"userName": username}
            if cursor:
                params["cursor"] = cursor
            try:
                resp = client.get(TWITTERAPI_USER_TWEETS_URL, params=params, headers=headers)
            except httpx.HTTPError:
                break
            if resp.status_code != 200:
                _check_discontinued(resp)
                break
            data, err = safe_json(resp)
            if err or not isinstance(data, dict):
                break
            tweets = _extract_tweets_list(data)
            if not tweets:
                break
            self._collect_from_tweets(
                tweets,
                now=now,
                seen_urls=seen_urls,
                records=records,
                cap=cap,
                fallback_username=username,
            )
            page += 1
            if not data.get("has_next_page") or not data.get("next_cursor"):
                break
            cursor = str(data["next_cursor"])

    def discover(self, query: str | None = None, *, limit: int = 100) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="TWITTERAPI_IO_KEY is not configured",
            )

        q_raw = (query or "").strip()
        queries = (
            [q_raw]
            if q_raw
            else [x.strip() for x in self._settings.twitter_default_queries.split(",") if x.strip()]
        )
        if not queries:
            queries = ['"link gacor"', '"link cuan"', '"togel"']

        raw_ref = f"twitter_x:q={','.join(queries)}"
        headers = {"X-API-Key": self._settings.twitterapi_io_key.get_secret_value().strip()}
        now = utcnow()
        cap = max(1, min(limit, 500))
        seen_urls: set[str] = set()
        seen_users: set[str] = set()
        records: list[DiscoveryRecord] = []
        last_err_res: DiscoveryResult | None = None

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            for q in queries:
                if len(records) >= cap:
                    break
                try:
                    resp = client.get(
                        TWITTERAPI_SEARCH_URL,
                        params={"query": q, "queryType": "Latest"},
                        headers=headers,
                    )
                except httpx.TimeoutException:
                    last_err_res = DiscoveryResult(
                        source=self.name,
                        method=self.method,
                        fetch_status=FetchStatus.TIMEOUT,
                        raw_ref=raw_ref,
                        error="twitterapi.io request timed out",
                    )
                    continue
                except httpx.HTTPError as e:
                    last_err_res = DiscoveryResult(
                        source=self.name,
                        method=self.method,
                        fetch_status=FetchStatus.NETWORK_ERROR,
                        raw_ref=raw_ref,
                        error=f"twitterapi.io network error: {type(e).__name__}",
                    )
                    continue

                if resp.status_code != 200:
                    _check_discontinued(resp)
                    last_err_res = error_result_from_response(
                        source=self.name, method=self.method, response=resp, raw_ref=raw_ref
                    )
                    continue

                data, err = safe_json(resp)
                if err or not isinstance(data, dict):
                    continue
                tweets = _extract_tweets_list(data)
                authors = self._collect_from_tweets(
                    tweets, now=now, seen_urls=seen_urls, records=records, cap=cap
                )
                for uname in authors:
                    if len(seen_users) >= self._settings.twitter_max_users_per_run:
                        break
                    if uname.lower() in seen_users or len(records) >= cap:
                        continue
                    seen_users.add(uname.lower())
                    self._pull_user_timeline(
                        client,
                        headers,
                        uname,
                        now=now,
                        seen_urls=seen_urls,
                        records=records,
                        cap=cap,
                    )
        except _ServiceDiscontinued:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.HTTP_ERROR,
                records=records,
                fetched_at=now,
                raw_ref=raw_ref,
                error="twitterapi.io HTTP 410: service_discontinued",
            )
        finally:
            if close_after:
                client.close()

        if not records and last_err_res is not None:
            return last_err_res

        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK if records else FetchStatus.EMPTY,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
        )
