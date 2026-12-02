"""Adapter URLhaus (abuse.ch, Auth-Key gratis).

Catatan domain: URLhaus adalah feed threat intel umum (malware/phishing), BUKAN sumber
khusus judol. Confidence diset rendah (low_general_threat_intel).
"""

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

URLHAUS_BASE_URL = "https://urlhaus-api.abuse.ch/v1"


class UrlhausSource(DiscoverySource):
    name = "urlhaus"
    method = "threat_intel_api"
    confidence = ConfidenceLevel.LOW_GENERAL_THREAT_INTEL
    requires_api_key = True
    description = (
        "abuse.ch URLhaus (threat intel umum — confidence rendah untuk judol; "
        "perlu Auth-Key gratis)"
    )
    default_rate_per_minute = 30.0
    default_daily_quota = 1000

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def is_configured(self) -> bool:
        return bool(self._settings.abuse_ch_auth_key.get_secret_value().strip())

    def discover(self, query: str | None = None, *, limit: int = 100) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="ABUSE_CH_AUTH_KEY is not configured",
            )

        capped_limit = max(1, min(limit, self._settings.discovery_max_limit, 1000))
        q = (query or "").strip()
        headers = {"Auth-Key": self._settings.abuse_ch_auth_key.get_secret_value().strip()}

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        if q:
            endpoint = f"{URLHAUS_BASE_URL}/tag/"
            raw_ref = f"{endpoint}?tag={q}"
        else:
            endpoint = f"{URLHAUS_BASE_URL}/urls/recent/limit/{capped_limit}/"
            raw_ref = endpoint

        try:
            if q:
                resp = client.post(endpoint, data={"tag": q}, headers=headers)
            else:
                resp = client.get(endpoint, headers=headers)
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="URLhaus request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"URLhaus network error: {type(e).__name__}",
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
                error=err or "URLhaus response is not a JSON object",
            )

        qstatus = str(data.get("query_status") or "").lower()
        if qstatus in {"no_results", "invalid_tag"}:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                raw_ref=raw_ref,
            )

        urls = data.get("urls")
        if not isinstance(urls, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error=f"URLhaus unexpected query_status={qstatus!r}",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []

        for item in urls:
            if not isinstance(item, dict):
                continue
            target = str(item.get("url") or item.get("host") or "").strip()
            if not target or target.lower() in seen:
                continue
            seen.add(target.lower())
            item_ref = str(item.get("urlhaus_reference") or raw_ref)
            records.append(
                DiscoveryRecord(
                    raw_target=target,
                    source=self.name,
                    method=self.method,
                    observed_at=now,
                    raw_ref=item_ref,
                    fetch_status=FetchStatus.OK.value,
                    confidence=self.confidence.value,
                    metadata={
                        "urlhaus_id": item.get("id"),
                        "threat": item.get("threat"),
                        "tags": item.get("tags"),
                    },
                )
            )
            if len(records) >= capped_limit:
                break

        status = FetchStatus.OK if records else FetchStatus.EMPTY
        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=status,
            records=records,
            fetched_at=now,
            raw_ref=raw_ref,
        )
