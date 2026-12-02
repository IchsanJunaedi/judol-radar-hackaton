"""Provider-Based Discovery: cari kandidat domain lewat nama/game provider di search engine."""

from collections.abc import Callable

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
from app.discovery.sources.search import BraveSearchSource, GoogleCseSource, SearxngSource
from app.providers.registry import resolve_provider


class ProviderDiscoverySource(DiscoverySource):
    name = "provider_discovery"
    method = "provider_search"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = False
    description = (
        "Provider-Based Discovery (Pragmatic Play, PG Soft, Habanero, Playtech, Microgaming) "
        "melalui search backend aktif (SearXNG / Brave / Google CSE)"
    )
    default_rate_per_minute = 8.0
    default_daily_quota = 300

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        search_sources: list[DiscoverySource] | None = None,
        backend_runner: Callable[[DiscoverySource, str, int], DiscoveryResult] | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = client
        self._search_sources = search_sources
        # Opsional: pemanggil (SourceRegistry) dapat menyuntik runner yang menerapkan rate
        # limiter & kuota per backend hulu. Tanpa runner, adapter memanggil backend langsung.
        self._backend_runner = backend_runner

    def set_backend_runner(
        self, runner: Callable[[DiscoverySource, str, int], DiscoveryResult] | None
    ) -> None:
        """Dipakai SourceRegistry agar setiap panggilan backend hulu menagih kuota/rate."""
        self._backend_runner = runner

    def _run_backend(self, backend: DiscoverySource, query: str, limit: int) -> DiscoveryResult:
        if self._backend_runner is not None:
            return self._backend_runner(backend, query, limit)
        return backend.discover(query, limit=limit)

    def _active_backends(self) -> list[DiscoverySource]:
        if self._search_sources is not None:
            return [s for s in self._search_sources if s.is_configured()]
        candidates: list[DiscoverySource] = [
            SearxngSource(settings=self._settings, client=self._client),
            BraveSearchSource(settings=self._settings, client=self._client),
            GoogleCseSource(settings=self._settings, client=self._client),
        ]
        return [s for s in candidates if s.is_configured()]

    def is_configured(self) -> bool:
        return bool(self._active_backends())

    def discover(self, query: str | None = None, *, limit: int = 20) -> DiscoveryResult:
        backends = self._active_backends()
        if not backends:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                error="No search backend configured (set SEARXNG_BASE_URL or BRAVE_SEARCH_API_KEY)",
            )

        profiles = resolve_provider(query)
        if not profiles:
            return DiscoveryResult(
                source=self.name,
                method=self.method,
                fetch_status=FetchStatus.EMPTY,
                error=f"unknown provider: {query}",
            )

        backend = backends[0]
        target_limit = max(1, min(limit, 50))
        query_count = sum(len(p.search_queries) for p in profiles)
        # Bagi kuota `limit` ke tiap query; hindari floor 5 yang memotong hasil per permintaan.
        per_query_limit = min(20, max(1, (target_limit + query_count - 1) // max(1, query_count)))
        now = utcnow()
        seen: set[str] = set()
        records: list[DiscoveryRecord] = []
        last_error: str | None = None
        last_status = FetchStatus.EMPTY
        stopped_early = False

        for profile in profiles:
            for q in profile.search_queries:
                if len(records) >= target_limit:
                    break
                res = self._run_backend(backend, q, per_query_limit)
                last_status = res.fetch_status
                if res.error:
                    last_error = res.error
                # Backend hulu sedang rate-limited / kuota habis: berhenti menembak query
                # berikutnya agar tidak memperparah blokir.
                if res.fetch_status in (
                    FetchStatus.RATE_LIMITED,
                    FetchStatus.QUOTA_EXHAUSTED,
                    FetchStatus.NOT_CONFIGURED,
                ):
                    stopped_early = True
                    break
                for rec in res.records:
                    key = rec.raw_target.lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    records.append(
                        DiscoveryRecord(
                            raw_target=rec.raw_target,
                            source=self.name,
                            method=self.method,
                            observed_at=now,
                            raw_ref=f"provider:{profile.slug}|{rec.raw_ref or q}",
                            fetch_status=FetchStatus.OK.value,
                            confidence=self.confidence.value,
                            metadata={
                                **rec.metadata,
                                "provider": profile.slug,
                                "provider_name": profile.display_name,
                                "search_backend": backend.name,
                            },
                        )
                    )
                    if len(records) >= target_limit:
                        break
            if len(records) >= target_limit or stopped_early:
                break

        if records:
            status = FetchStatus.OK
            err = None
        elif last_status in (
            FetchStatus.TIMEOUT,
            FetchStatus.NETWORK_ERROR,
            FetchStatus.RATE_LIMITED,
        ):
            status = last_status
            err = last_error
        else:
            status = FetchStatus.EMPTY
            err = last_error

        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=status,
            records=records,
            fetched_at=now,
            raw_ref=f"provider_discovery:q={query or 'all'}",
            error=err,
        )
