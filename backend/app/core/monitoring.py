"""Monitoring runtime (latency, error rate, uptime) & auth brute-force rate limiter."""

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class _AuthFailureBucket:
    failures: deque[float] = field(default_factory=deque)
    locked_until: float = 0.0


class AuthRateLimiter:
    """Guard brute-force token per client key (sliding window + lockout sementara)."""

    def __init__(
        self,
        *,
        max_failures: int = 10,
        window_seconds: float = 60.0,
        lockout_seconds: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max(1, max_failures)
        self.window_seconds = max(1.0, window_seconds)
        self.lockout_seconds = max(1.0, lockout_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, _AuthFailureBucket] = {}

    def check_allowed(self, key: str) -> tuple[bool, float]:
        """Return (diizinkan, sisa_lockout_detik)."""
        now = self._clock()
        with self._lock:
            b = self._buckets.get(key)
            if b is None:
                return True, 0.0
            if b.locked_until > now:
                return False, round(b.locked_until - now, 2)
            return True, 0.0

    def record_failure(self, key: str) -> float:
        """Catat kegagalan auth; return durasi lockout bila melewati ambang batas (0 jika belum)."""
        now = self._clock()
        cutoff = now - self.window_seconds
        with self._lock:
            b = self._buckets.setdefault(key, _AuthFailureBucket())
            while b.failures and b.failures[0] < cutoff:
                b.failures.popleft()
            b.failures.append(now)
            if len(b.failures) >= self.max_failures:
                b.locked_until = now + self.lockout_seconds
                b.failures.clear()
                return self.lockout_seconds
            return 0.0

    def record_success(self, key: str) -> None:
        with self._lock:
            self._buckets.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class RuntimeMonitor:
    """Pengumpul metrik runtime ringan in-memory (request count, 4xx/5xx, p50/p95 latency)."""

    def __init__(
        self,
        *,
        max_samples: int = 2000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock
        self._started_at = clock()
        self._lock = threading.Lock()
        self._total_requests = 0
        self._errors_4xx = 0
        self._errors_5xx = 0
        self._latencies_ms: deque[float] = deque(maxlen=max_samples)
        self._by_route: dict[str, int] = {}

    def record_request(self, path: str, status_code: int, elapsed_ms: float) -> None:
        with self._lock:
            self._total_requests += 1
            if 400 <= status_code < 500:
                self._errors_4xx += 1
            elif status_code >= 500:
                self._errors_5xx += 1
            self._latencies_ms.append(max(0.0, elapsed_ms))
            self._by_route[path] = self._by_route.get(path, 0) + 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            lats = sorted(self._latencies_ms)
            uptime = max(0.0, self._clock() - self._started_at)
            if lats:
                avg_ms = round(sum(lats) / len(lats), 2)
                p50_ms = round(lats[int(0.50 * (len(lats) - 1))], 2)
                p95_ms = round(lats[int(0.95 * (len(lats) - 1))], 2)
            else:
                avg_ms = p50_ms = p95_ms = 0.0
            top_routes = sorted(self._by_route.items(), key=lambda kv: -kv[1])[:10]
            return {
                "uptime_seconds": round(uptime, 2),
                "total_requests": self._total_requests,
                "errors_4xx": self._errors_4xx,
                "errors_5xx": self._errors_5xx,
                "latency_ms": {"avg": avg_ms, "p50": p50_ms, "p95": p95_ms},
                "top_routes": dict(top_routes),
            }

    def reset(self) -> None:
        with self._lock:
            self._total_requests = 0
            self._errors_4xx = 0
            self._errors_5xx = 0
            self._latencies_ms.clear()
            self._by_route.clear()


_global_monitor = RuntimeMonitor()
_global_auth_limiter = AuthRateLimiter()


def get_runtime_monitor() -> RuntimeMonitor:
    return _global_monitor


def get_auth_rate_limiter() -> AuthRateLimiter:
    return _global_auth_limiter
