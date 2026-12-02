"""Regresi P1 #15: limit discovery dibagi rata ke tiap query provider."""

import httpx

from app.core.config import Settings
from app.discovery.base import DiscoveryRecord, DiscoveryResult, FetchStatus
from app.discovery.sources.provider import ProviderDiscoverySource
from app.providers.registry import PROVIDER_REGISTRY


class _CountingBackend:
    name = "mock_backend"
    method = "mock"

    def __init__(self) -> None:
        self.limits: list[int] = []

    def is_configured(self) -> bool:
        return True

    def discover(self, query: str | None = None, *, limit: int = 20) -> DiscoveryResult:
        self.limits.append(limit)
        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK,
            records=[
                DiscoveryRecord(
                    raw_target=f"https://hit-{len(self.limits)}.xyz/",
                    source=self.name,
                    method=self.method,
                    raw_ref=query or "q",
                    fetch_status="ok",
                )
            ],
        )


def test_per_query_limit_divides_target_limit():
    st = Settings(searxng_base_url="http://searxng.test")
    backend = _CountingBackend()
    src = ProviderDiscoverySource(
        settings=st,
        client=httpx.Client(),
        search_sources=[backend],
        backend_runner=lambda b, q, lim: b.discover(q, limit=lim),
    )
    target_limit = 20
    query_count = len(PROVIDER_REGISTRY[0].search_queries)
    expected_per = min(20, max(1, (target_limit + query_count - 1) // max(1, query_count)))
    assert expected_per == 4

    res = src.discover("pragmatic_play", limit=target_limit)
    assert res.fetch_status == FetchStatus.OK
    assert backend.limits
    assert all(lim == expected_per for lim in backend.limits)
