from datetime import UTC, datetime, timedelta

import pytest

from app.discovery.base import (
    ConfidenceLevel,
    DiscoveryRecord,
    DiscoveryResult,
    DiscoverySource,
    FetchStatus,
    QuotaExhaustedError,
    RateLimitError,
)
from app.discovery.rate_limit import QuotaManager, TokenBucketRateLimiter
from app.discovery.registry import SourceRegistry


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.t = start
        self.slept: list[float] = []

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += seconds

    def advance(self, seconds: float) -> None:
        self.t += seconds


class _FakeDateTimeClock:
    def __init__(self, dt: datetime) -> None:
        self.current = dt

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs: float) -> None:
        self.current += timedelta(**kwargs)


class _DummySource(DiscoverySource):
    name = "dummy"
    method = "custom_api"
    confidence = ConfidenceLevel.LEAD
    requires_api_key = False
    default_rate_per_minute = 60.0
    default_daily_quota = 5

    def __init__(
        self,
        *,
        configured: bool = True,
        result: DiscoveryResult | None = None,
        exc: Exception | None = None,
    ) -> None:
        self._configured = configured
        self._result = result
        self._exc = exc
        self.calls = 0

    def is_configured(self) -> bool:
        return self._configured

    def discover(self, query: str | None = None, *, limit: int = 100) -> DiscoveryResult:
        self.calls += 1
        if self._exc is not None:
            raise self._exc
        if self._result is not None:
            return self._result
        return DiscoveryResult(
            source=self.name,
            method=self.method,
            fetch_status=FetchStatus.OK,
            records=[
                DiscoveryRecord(
                    raw_target="example-lead.com",
                    source=self.name,
                    method=self.method,
                    raw_ref=f"dummy:{query}",
                )
            ],
        )


def test_token_bucket_burst_refill_and_wait():
    clock = _FakeClock()
    lim = TokenBucketRateLimiter(60.0, burst=2.0, clock=clock.now, sleep=clock.sleep)

    assert lim.try_acquire() == (True, 0.0)
    assert lim.try_acquire() == (True, 0.0)

    ok, wait = lim.try_acquire()
    assert not ok and pytest.approx(wait, rel=1e-3) == 1.0

    # Tidak menunggu jika max_wait_seconds terlalu kecil
    ok2, wait2 = lim.acquire(max_wait_seconds=0.5)
    assert not ok2 and pytest.approx(wait2, rel=1e-3) == 1.0
    assert clock.slept == []

    # Menunggu saat wait <= max_wait_seconds
    ok3, _ = lim.acquire(max_wait_seconds=1.5)
    assert ok3 and len(clock.slept) == 1 and pytest.approx(clock.slept[0], rel=1e-3) == 1.0

    # Refill setelah waktu maju
    clock.advance(2.0)
    assert lim.try_acquire()[0] is True


def test_token_bucket_invalid_params():
    with pytest.raises(ValueError):
        TokenBucketRateLimiter(0)
    with pytest.raises(ValueError):
        TokenBucketRateLimiter(10, burst=0.5)


def test_quota_manager_daily_limit_rollover_and_cooldown():
    dt_clock = _FakeDateTimeClock(datetime(2026, 5, 1, 23, 59, 0, tzinfo=UTC))
    qm = QuotaManager(now_fn=dt_clock)
    qm.configure("src", daily_limit=2)

    assert qm.check_and_consume("src") == 1
    assert qm.check_and_consume("src") == 0

    with pytest.raises(QuotaExhaustedError):
        qm.check_and_consume("src")

    # Lewati tengah malam UTC -> kuota reset
    dt_clock.advance(minutes=2)
    assert qm.check_and_consume("src") == 1

    # Upstream rate limit cooldown
    qm.record_upstream_rate_limit("src", retry_after_seconds=30.0)
    with pytest.raises(RateLimitError) as exc_info:
        qm.check_and_consume("src")
    assert exc_info.value.retry_after is not None and exc_info.value.retry_after > 0

    # Setelah cooldown lewat -> diizinkan kembali
    dt_clock.advance(seconds=31)
    assert qm.check_and_consume("src") == 0


def test_registry_modular_register_and_unconfigured_source():
    reg = SourceRegistry()
    unconf = _DummySource(configured=False)
    reg.register(unconf)

    assert reg.list_names() == ["dummy"]
    assert reg.configured_sources() == []

    res = reg.discover("dummy", query="test")
    assert res.fetch_status == FetchStatus.NOT_CONFIGURED
    assert unconf.calls == 0

    with pytest.raises(ValueError):
        reg.register(unconf)
    with pytest.raises(KeyError):
        reg.get("nonexistent")


def test_registry_enforces_local_rate_limit_and_daily_quota():
    clock = _FakeClock()
    dt_clock = _FakeDateTimeClock(datetime(2026, 5, 1, 12, 0, 0, tzinfo=UTC))
    reg = SourceRegistry(clock=clock.now, now_fn=dt_clock)
    src = _DummySource()
    reg.register(src, rate_per_minute=60.0, daily_quota=2, burst=1.0)

    r1 = reg.discover("dummy", query="a")
    assert r1.fetch_status == FetchStatus.OK and r1.quota_remaining == 1

    # Request kedua langsung -> kena local rate limit
    r2 = reg.discover("dummy", query="b")
    assert r2.fetch_status == FetchStatus.RATE_LIMITED and r2.retry_after_seconds is not None
    assert src.calls == 1

    # Maju 2 detik -> sukses dan kuota habis setelahnya
    clock.advance(2.0)
    r3 = reg.discover("dummy", query="c")
    assert r3.fetch_status == FetchStatus.OK and r3.quota_remaining == 0

    clock.advance(2.0)
    r4 = reg.discover("dummy", query="d")
    assert r4.fetch_status == FetchStatus.QUOTA_EXHAUSTED and r4.quota_remaining == 0
    assert src.calls == 2


def test_registry_propagates_upstream_rate_limit_quota_and_errors():
    clock = _FakeClock()
    dt_clock = _FakeDateTimeClock(datetime(2026, 5, 1, 12, 0, 0, tzinfo=UTC))
    reg = SourceRegistry(clock=clock.now, now_fn=dt_clock)

    rl_res = DiscoveryResult(
        source="dummy",
        method="custom_api",
        fetch_status=FetchStatus.RATE_LIMITED,
        error="HTTP 429",
        retry_after_seconds=45.0,
    )
    src = _DummySource(result=rl_res)
    reg.register(src, rate_per_minute=600.0, daily_quota=10, burst=5.0)

    first = reg.discover("dummy")
    assert first.fetch_status == FetchStatus.RATE_LIMITED and src.calls == 1

    # Panggilan berikutnya tidak memukul upstream karena cooldown tercatat di QuotaManager
    second = reg.discover("dummy")
    assert second.fetch_status == FetchStatus.RATE_LIMITED and src.calls == 1

    # Adapter yang crash mendadak tetap terdegradasi aman
    reg.unregister("dummy")
    broken = _DummySource(exc=RuntimeError("boom"))
    reg.register(broken)
    third = reg.discover("dummy")
    assert third.fetch_status == FetchStatus.NETWORK_ERROR
    assert "RuntimeError" in (third.error or "")
