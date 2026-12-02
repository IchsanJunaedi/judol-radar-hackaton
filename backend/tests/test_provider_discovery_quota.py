"""Test P0 #7: provider_discovery harus menagih rate/kuota per panggilan backend hulu."""

import httpx

from app.core.config import Settings
from app.discovery.base import FetchStatus
from app.discovery.registry import SourceRegistry
from app.discovery.sources.provider import ProviderDiscoverySource
from app.discovery.sources.search import SearxngSource


def _searxng_client(calls: list[str]) -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.params.get("q", ""))
        return httpx.Response(
            200,
            json={"results": [{"url": "https://kandidat-xyz.xyz/daftar", "title": "slot"}]},
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_provider_discovery_charges_quota_per_upstream_call():
    """Regresi audit P0 #7: 12 query hulu tidak boleh dihitung sebagai 1 kuota."""
    calls: list[str] = []
    st = Settings(searxng_base_url="http://searxng.test")
    client = _searxng_client(calls)

    registry = SourceRegistry()
    # Kuota kecil: 3. Dengan akuntansi per-query, run harus berhenti setelah 3 panggilan.
    registry.register(SearxngSource(settings=st, client=client), daily_quota=3)
    registry.register(ProviderDiscoverySource(settings=st, client=client), daily_quota=100)

    result = registry.discover("provider_discovery", query=None, limit=50)

    # Tanpa perbaikan, adapter menembak 12 request sambil hanya menagih 1 kuota. Dengan
    # guard per-backend, panggilan yang ditolak kuota tidak pernah dikirim ke SearXNG.
    assert len(calls) == 2, f"expected 2 upstream calls before quota block, got {len(calls)}"
    assert result.fetch_status in {FetchStatus.OK, FetchStatus.QUOTA_EXHAUSTED}
    backend_quota = registry.source_status("searxng")["quota"]
    assert backend_quota["used_today"] == 2  # request ke-3 ditolak sebelum dikirim
    client.close()


def test_provider_discovery_stops_early_when_backend_rate_limited():
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.params.get("q", ""))
        return httpx.Response(429, headers={"Retry-After": "30"})

    st = Settings(searxng_base_url="http://searxng.test")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        registry = SourceRegistry()
        registry.register(SearxngSource(settings=st, client=client), daily_quota=None)
        registry.register(ProviderDiscoverySource(settings=st, client=client), daily_quota=None)
        result = registry.discover("provider_discovery", query=None, limit=50)

    # Backend 429: adapter berhenti, tidak menembak 12 query sekaligus.
    assert len(calls) == 1
    assert result.fetch_status == FetchStatus.RATE_LIMITED


def test_provider_discovery_without_registry_still_calls_backend_directly():
    """Kompatibilitas: pemakaian langsung tanpa registry harus tetap berfungsi."""
    calls: list[str] = []
    st = Settings(searxng_base_url="http://searxng.test")
    with _searxng_client(calls) as client:
        src = ProviderDiscoverySource(settings=st, client=client)
        res = src.discover("Pragmatic Play", limit=5)
    assert res.fetch_status == FetchStatus.OK
    assert len(calls) >= 1
