"""Adapter Certificate Transparency via crt.sh (gratis, tanpa API key, tanpa SLA)."""

from urllib.parse import urlencode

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

CRTSH_ENDPOINT = "https://crt.sh/"


class CrtShSource(DiscoverySource):
    name = "crtsh"
    method = "ct_log"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = False
    description = (
        "Certificate Transparency logs (crt.sh) — lead domain/subdomain dari sertifikat publik"
    )
    default_rate_per_minute = 10.0  # crt.sh sering lambat; jaga rate rendah
    default_daily_quota = None

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client

    def discover(self, query: str | None = None, *, limit: int = 100) -> DiscoveryResult:
        q = (query or "").strip()
        if not q:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                error="query required for crt.sh (e.g. '%.example.com' or '%slot%')",
            )
        capped_limit = max(1, min(limit, self._settings.discovery_max_limit))
        params = {"q": q, "output": "json"}
        raw_ref = f"{CRTSH_ENDPOINT}?{urlencode(params)}"

        close_after = self._client is None
        client = self._client or make_http_client(self._settings)
        try:
            resp = client.get(CRTSH_ENDPOINT, params=params)
        except httpx.TimeoutException:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.TIMEOUT,
                raw_ref=raw_ref,
                error="crt.sh request timed out",
            )
        except httpx.HTTPError as e:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                raw_ref=raw_ref,
                error=f"crt.sh network error: {type(e).__name__}",
            )
        finally:
            if close_after:
                client.close()

        if resp.status_code != 200:
            return error_result_from_response(
                source=self.name, method=self.method, response=resp, raw_ref=raw_ref
            )

        if not resp.text.strip():
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                raw_ref=raw_ref,
            )

        data, err = safe_json(resp)
        if err or not isinstance(data, list):
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.PARSE_ERROR,
                raw_ref=raw_ref,
                error=err or "crt.sh response is not a JSON list",
            )

        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []

        for entry in data:
            if not isinstance(entry, dict):
                continue
            cert_id = entry.get("id")
            cert_ref = f"https://crt.sh/?id={cert_id}" if cert_id is not None else raw_ref
            names_raw = str(entry.get("name_value") or entry.get("common_name") or "")
            for line in names_raw.splitlines():
                candidate = line.strip().lower()
                if not candidate or "@" in candidate or " " in candidate:
                    continue
                if candidate.startswith("*."):
                    candidate = candidate[2:]
                if not candidate or candidate in seen:
                    continue
                seen.add(candidate)
                records.append(
                    DiscoveryRecord(
                        raw_target=candidate,
                        source=self.name,
                        method=self.method,
                        observed_at=now,
                        raw_ref=cert_ref,
                        fetch_status=FetchStatus.OK.value,
                        confidence=self.confidence.value,
                        metadata={
                            "query": q,
                            "cert_id": cert_id,
                            "issuer_name": entry.get("issuer_name"),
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
