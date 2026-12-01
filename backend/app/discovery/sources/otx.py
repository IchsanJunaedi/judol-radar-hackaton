"""Adapter AlienVault OTX (API gratis ber-key).

Catatan domain: OTX adalah threat intel umum, BUKAN sumber khusus judol.
Confidence diset rendah (low_general_threat_intel).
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

OTX_BASE_URL = "https://otx.alienvault.com/api/v1"
_INDICATOR_TYPES = {"domain", "hostname", "url", "uri"}


class OtxSource(DiscoverySource):
    name = "otx"
    method = "threat_intel_api"
    confidence = ConfidenceLevel.LOW_GENERAL_THREAT_INTEL
    requires_api_key = True
    description = (
        "AlienVault OTX (threat intel umum — confidence rendah untuk judol, perlu API key gratis)"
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
        return bool(self._settings.otx_api_key.get_secret_value().strip())

    def discover(self, query: str | None = None, *, limit: int = 100) -> DiscoveryResult:
        if not self.is_configured():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="OTX_API_KEY is not configured",
            )

        capped_limit = max(1, min(limit, self._settings.discovery_max_limit))
        q = (query or "").strip()
        if q:
            endpoint = f"{OTX_BASE_URL}/search/pulses"
            params: dict[str, str | int] = {"q": q, "limit": min(capped_limit, 50)}
            raw_ref = f"{endpoint}?q={q}"
        else:
            endpoint = f"{OTX_BASE_URL}/pulses/subscribed"
            params = {"limit": min(capped_limit, 50)}
            raw_ref = endpoint

        headers = {"X-OTX-API-KEY": self._settings.otx_api_key.get_secret_value().strip()}

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.get(endpoint, params=params, headers=headers)
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="OTX request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"OTX network error: {type(e).__name__}",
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
                error=err or "OTX response is not a JSON object",
            )

        pulses = data.get("results")
        if not isinstance(pulses, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error="OTX response missing 'results' list",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []

        for pulse in pulses:
            if not isinstance(pulse, dict):
                continue
            pulse_id = pulse.get("id")
            pulse_ref = (
                f"https://otx.alienvault.com/pulse/{pulse_id}" if pulse_id else raw_ref
            )
            indicators = pulse.get("indicators") or []
            if not isinstance(indicators, list):
                continue
            for ind in indicators:
                if not isinstance(ind, dict):
                    continue
                ind_type = str(ind.get("type") or "").strip().lower()
                if ind_type not in _INDICATOR_TYPES:
                    continue
                target = str(ind.get("indicator") or "").strip()
                if not target or target.lower() in seen:
                    continue
                seen.add(target.lower())
                records.append(
                    DiscoveryRecord(
                        raw_target=target,
                        source=self.name,
                        method=self.method,
                        observed_at=now,
                        raw_ref=pulse_ref,
                        fetch_status=FetchStatus.OK.value,
                        confidence=self.confidence.value,
                        metadata={
                            "pulse_id": pulse_id,
                            "pulse_name": pulse.get("name"),
                            "indicator_type": ind_type,
                        },
                    )
                )
                if len(records) >= capped_limit:
                    break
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
