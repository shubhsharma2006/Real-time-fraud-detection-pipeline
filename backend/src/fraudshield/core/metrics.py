"""In-process thread-safe metrics for latency, throughput, and decisions."""

from __future__ import annotations

from collections import Counter
import threading
from typing import Any


class MetricsRegistry:
    """Tracks API throughput, decision counts, and latency."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests_total: int = 0
        self.errors_total: int = 0
        self.degraded_requests_total: int = 0
        self.redis_errors_total: int = 0
        self.decisions: Counter[str] = Counter()
        self.latency_ms_sum: float = 0.0
        self.latency_ms_max: float = 0.0

    def record_prediction(self, decision: str, latency_ms: float, degraded: bool = False) -> None:
        with self._lock:
            self.requests_total += 1
            if degraded:
                self.degraded_requests_total += 1
            self.decisions[decision] += 1
            self.latency_ms_sum += latency_ms
            if latency_ms > self.latency_ms_max:
                self.latency_ms_max = latency_ms

    def record_redis_error(self) -> None:
        with self._lock:
            self.redis_errors_total += 1

    def record_error(self) -> None:
        with self._lock:
            self.errors_total += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            avg = (self.latency_ms_sum / self.requests_total) if self.requests_total else 0.0
            return {
                "requests_total": self.requests_total,
                "errors_total": self.errors_total,
                "degraded_requests_total": self.degraded_requests_total,
                "redis_errors_total": self.redis_errors_total,
                "decisions": dict(self.decisions),
                "avg_latency_ms": round(avg, 3),
                "max_latency_ms": round(self.latency_ms_max, 3),
            }


metrics_registry = MetricsRegistry()
