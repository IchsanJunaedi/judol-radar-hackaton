"""Rate limiter (token bucket) dan pelacak kuota harian per sumber discovery."""

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from app.discovery.base import QuotaExhaustedError, RateLimitError, utcnow


class TokenBucketRateLimiter:
    """Token bucket thread-safe dengan clock/sleep yang dapat disuntik untuk unit test."""

    def __init__(
        self,
        rate_per_minute: float,
        *,
        burst: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if rate_per_minute <= 0:
            raise ValueError("rate_per_minute must be positive")
        if burst < 1.0:
            raise ValueError("burst must be >= 1.0")
        self._rate_per_second = rate_per_minute / 60.0
        self._capacity = float(burst)
        self._tokens = float(burst)
        self._clock = clock
        self._sleep = sleep
        self._last_refill = clock()
        self._lock = threading.Lock()

    def _refill_locked(self, now: float) -> None:
        elapsed = max(0.0, now - self._last_refill)
        if elapsed > 0:
            self._tokens = min(self._capacity, self._tokens + elapsed * self._rate_per_second)
            self._last_refill = now

    def try_acquire(self, tokens: float = 1.0) -> tuple[bool, float]:
        """Return (berhasil, estimasi_tunggu_detik). Tidak pernah blocking."""
        with self._lock:
            now = self._clock()
            self._refill_locked(now)
            if self._tokens >= tokens:
                self._tokens -= tokens
                return True, 0.0
            deficit = tokens - self._tokens
            wait = deficit / self._rate_per_second
            return False, wait

    def acquire(self, tokens: float = 1.0, *, max_wait_seconds: float = 0.0) -> tuple[bool, float]:
        """Coba ambil token; tunggu hanya jika wait <= max_wait_seconds."""
        ok, wait = self.try_acquire(tokens)
        if ok:
            return True, 0.0
        if max_wait_seconds <= 0 or wait > max_wait_seconds:
            return False, wait
        self._sleep(wait)
        return self.try_acquire(tokens)


def _next_utc_midnight(now: datetime) -> datetime:
    utc_now = now.astimezone(UTC)
    next_day = utc_now.date() + timedelta(days=1)
    return datetime(next_day.year, next_day.month, next_day.day, tzinfo=UTC)


@dataclass
class _SourceQuota:
    daily_limit: int | None
    day_key: str
    used_today: int = 0
    cooldown_until: datetime | None = None
    exhausted_until: datetime | None = None


class QuotaManager:
    """Lacak kuota harian, cooldown HTTP 429, dan status kuota habis per sumber."""

    def __init__(self, *, now_fn: Callable[[], datetime] = utcnow) -> None:
        self._now = now_fn
        self._lock = threading.Lock()
        self._states: dict[str, _SourceQuota] = {}

    def configure(self, source: str, daily_limit: int | None) -> None:
        with self._lock:
            today = self._now().astimezone(UTC).date().isoformat()
            prev = self._states.get(source)
            if prev is None:
                self._states[source] = _SourceQuota(daily_limit=daily_limit, day_key=today)
            else:
                prev.daily_limit = daily_limit

    def _get_or_rollover_locked(self, source: str, now: datetime) -> _SourceQuota:
        today = now.astimezone(UTC).date().isoformat()
        state = self._states.get(source)
        if state is None:
            state = _SourceQuota(daily_limit=None, day_key=today)
            self._states[source] = state
        elif state.day_key != today:
            state.day_key = today
            state.used_today = 0
            if state.exhausted_until is not None and state.exhausted_until <= now:
                state.exhausted_until = None
        if state.cooldown_until is not None and state.cooldown_until <= now:
            state.cooldown_until = None
        if state.exhausted_until is not None and state.exhausted_until <= now:
            state.exhausted_until = None
        return state

    def check_and_consume(self, source: str) -> int | None:
        """Validasi kuota/cooldown lalu catat 1 request. Return sisa kuota harian (atau None)."""
        with self._lock:
            now = self._now()
            st = self._get_or_rollover_locked(source, now)
            if st.exhausted_until is not None and st.exhausted_until > now:
                raise QuotaExhaustedError(
                    f"source '{source}' quota exhausted until {st.exhausted_until.isoformat()}",
                    reset_at=st.exhausted_until,
                )
            if st.cooldown_until is not None and st.cooldown_until > now:
                remaining = (st.cooldown_until - now).total_seconds()
                raise RateLimitError(
                    f"source '{source}' in rate-limit cooldown ({remaining:.1f}s remaining)",
                    retry_after=remaining,
                )
            if st.daily_limit is not None and st.used_today >= st.daily_limit:
                reset_at = _next_utc_midnight(now)
                st.exhausted_until = reset_at
                raise QuotaExhaustedError(
                    f"source '{source}' reached daily quota ({st.daily_limit})",
                    reset_at=reset_at,
                )
            st.used_today += 1
            if st.daily_limit is None:
                return None
            return max(0, st.daily_limit - st.used_today)

    def record_upstream_rate_limit(self, source: str, retry_after_seconds: float = 60.0) -> None:
        with self._lock:
            now = self._now()
            st = self._get_or_rollover_locked(source, now)
            delay = max(1.0, float(retry_after_seconds))
            st.cooldown_until = now + timedelta(seconds=delay)

    def record_upstream_quota_exhausted(
        self, source: str, reset_at: datetime | None = None
    ) -> None:
        with self._lock:
            now = self._now()
            st = self._get_or_rollover_locked(source, now)
            st.exhausted_until = reset_at or _next_utc_midnight(now)

    def clear(self, source: str) -> None:
        with self._lock:
            self._states.pop(source, None)

    def status(self, source: str) -> dict[str, Any]:
        with self._lock:
            now = self._now()
            st = self._get_or_rollover_locked(source, now)
            remaining = (
                None if st.daily_limit is None else max(0, st.daily_limit - st.used_today)
            )
            return {
                "day": st.day_key,
                "used_today": st.used_today,
                "daily_limit": st.daily_limit,
                "remaining_today": remaining,
                "cooldown_until": st.cooldown_until.isoformat() if st.cooldown_until else None,
                "exhausted_until": st.exhausted_until.isoformat() if st.exhausted_until else None,
            }
