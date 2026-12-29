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

    def to_prometheus_text(self) -> str:
        """Render current metrics in Prometheus / OpenMetrics 0.0.4 text format."""
        snap = self.snapshot()
        lines = [
            "# HELP fraudshield_requests_total Total scored transactions.",
            "# TYPE fraudshield_requests_total counter",
            f"fraudshield_requests_total {snap['requests_total']}",
            "# HELP fraudshield_errors_total Total unhandled prediction errors.",
            "# TYPE fraudshield_errors_total counter",
            f"fraudshield_errors_total {snap['errors_total']}",
            "# HELP fraudshield_degraded_requests_total Predictions served in degraded mode.",
            "# TYPE fraudshield_degraded_requests_total counter",
            f"fraudshield_degraded_requests_total {snap['degraded_requests_total']}",
            "# HELP fraudshield_redis_errors_total Redis operation failures observed.",
            "# TYPE fraudshield_redis_errors_total counter",
            f"fraudshield_redis_errors_total {snap['redis_errors_total']}",
            "# HELP fraudshield_latency_ms_avg Average scoring latency in milliseconds.",
            "# TYPE fraudshield_latency_ms_avg gauge",
            f"fraudshield_latency_ms_avg {snap['avg_latency_ms']}",
            "# HELP fraudshield_latency_ms_max Maximum observed scoring latency in milliseconds.",
            "# TYPE fraudshield_latency_ms_max gauge",
            f"fraudshield_latency_ms_max {snap['max_latency_ms']}",
            "# HELP fraudshield_decisions_total Predictions grouped by decision.",
            "# TYPE fraudshield_decisions_total counter",
        ]
        for decision, count in sorted(snap["decisions"].items()):
            lines.append(f'fraudshield_decisions_total{{decision="{decision}"}} {count}')
        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
