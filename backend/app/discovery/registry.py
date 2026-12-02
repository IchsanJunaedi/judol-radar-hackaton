"""Registry adapter sumber discovery dengan rate limiting & quota handling terintegrasi."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.discovery.base import (
    DiscoveryResult,
    DiscoverySource,
    FetchStatus,
    QuotaExhaustedError,
    RateLimitError,
    utcnow,
)
from app.discovery.rate_limit import QuotaManager, TokenBucketRateLimiter


class SourceRegistry:
    """Kelola adapter DiscoverySource secara modular tanpa mengubah core."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        now_fn: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sources: dict[str, DiscoverySource] = {}
        self._limiters: dict[str, TokenBucketRateLimiter] = {}
        self._quota = QuotaManager(now_fn=now_fn)
        self._clock = clock
        self._now_fn = now_fn

    def register(
        self,
        source: DiscoverySource,
        *,
        rate_per_minute: float | None = None,
        daily_quota: int | None = None,
        burst: float = 2.0,
    ) -> None:
        if source.name in self._sources:
            raise ValueError(f"discovery source '{source.name}' already registered")
        rpm = rate_per_minute if rate_per_minute is not None else source.default_rate_per_minute
        quota = daily_quota if daily_quota is not None else source.default_daily_quota
        limiter_kwargs: dict[str, Any] = {"burst": burst}
        if self._clock is not None:
            limiter_kwargs["clock"] = self._clock
        self._sources[source.name] = source
        self._limiters[source.name] = TokenBucketRateLimiter(rpm, **limiter_kwargs)
        self._quota.configure(source.name, quota)
        self._wire_composite_source(source)

    def _wire_composite_source(self, source: DiscoverySource) -> None:
        """Sambungkan sumber komposit (mis. provider_discovery) ke guard per-backend.

        Tanpa ini, satu `provider_discovery.discover()` menjalankan 12 request ke SearXNG
        tetapi registry hanya menagih 1 token/kuota (audit P0 #7).
        """
        setter = getattr(source, "set_backend_runner", None)
        if callable(setter):

            def _run_backend(
                backend: DiscoverySource, query: str, limit: int
            ) -> DiscoveryResult:
                if backend.name in self._sources:
                    return self.discover(backend.name, query=query, limit=limit)
                return backend.discover(query=query, limit=limit)

            setter(_run_backend)

    def unregister(self, name: str) -> None:
        self._sources.pop(name, None)
        self._limiters.pop(name, None)
        self._quota.clear(name)

    def get(self, name: str) -> DiscoverySource:
        if name not in self._sources:
            raise KeyError(f"unknown discovery source: {name}")
        return self._sources[name]

    def list_names(self) -> list[str]:
        return list(self._sources.keys())

    def list_sources(self) -> list[DiscoverySource]:
        return list(self._sources.values())

    def configured_sources(self) -> list[DiscoverySource]:
        return [s for s in self._sources.values() if s.is_configured()]

    def source_status(self, name: str) -> dict[str, Any]:
        src = self.get(name)
        return {**src.info(), "quota": self._quota.status(name)}

    def all_statuses(self) -> list[dict[str, Any]]:
        return [self.source_status(name) for name in self._sources]

    def discover(
        self,
        name: str,
        query: str | None = None,
        *,
        limit: int = 100,
        max_wait_seconds: float = 0.0,
    ) -> DiscoveryResult:
        """Jalankan satu sumber melalui guard konfigurasi, rate limit, dan kuota."""
        src = self.get(name)
        if not src.is_configured():
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.NOT_CONFIGURED,
                fetched_at=self._now_fn(),
                error=f"source '{src.name}' is not configured (missing API key)",
            )

        limiter = self._limiters[name]
        allowed, wait = limiter.acquire(max_wait_seconds=max_wait_seconds)
        if not allowed:
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.RATE_LIMITED,
                fetched_at=self._now_fn(),
                error=f"local rate limit reached for '{src.name}'",
                retry_after_seconds=round(wait, 2),
            )

        try:
            remaining = self._quota.check_and_consume(name)
        except QuotaExhaustedError as e:
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.QUOTA_EXHAUSTED,
                fetched_at=self._now_fn(),
                error=str(e),
                quota_remaining=0,
            )
        except RateLimitError as e:
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.RATE_LIMITED,
                fetched_at=self._now_fn(),
                error=str(e),
                retry_after_seconds=e.retry_after,
            )

        try:
            result = src.discover(query=query, limit=limit)
        except QuotaExhaustedError as e:
            self._quota.record_upstream_quota_exhausted(name, reset_at=e.reset_at)
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.QUOTA_EXHAUSTED,
                fetched_at=self._now_fn(),
                error=str(e),
                quota_remaining=0,
            )
        except RateLimitError as e:
            retry_after = e.retry_after if e.retry_after is not None else 60.0
            self._quota.record_upstream_rate_limit(name, retry_after_seconds=retry_after)
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.RATE_LIMITED,
                fetched_at=self._now_fn(),
                error=str(e),
                retry_after_seconds=retry_after,
            )
        except Exception as e:
            return DiscoveryResult(
                source=src.name,
                method=src.method,
                fetch_status=FetchStatus.NETWORK_ERROR,
                fetched_at=self._now_fn(),
                error=f"unexpected adapter error: {type(e).__name__}: {e}",
            )

        # Sinkronkan sinyal rate-limit / kuota habis dari respons upstream.
        if result.fetch_status == FetchStatus.RATE_LIMITED:
            self._quota.record_upstream_rate_limit(
                name, retry_after_seconds=result.retry_after_seconds or 60.0
            )
        elif result.fetch_status == FetchStatus.QUOTA_EXHAUSTED:
            self._quota.record_upstream_quota_exhausted(name)
            result.quota_remaining = 0
        elif result.quota_remaining is None:
            result.quota_remaining = remaining

        return result
