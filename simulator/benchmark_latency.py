"""In-process ASGI latency & throughput benchmark for /api/v1/detect."""

from __future__ import annotations

import statistics
import tempfile
import time

from fastapi.testclient import TestClient

from fraudshield.core.config import Settings
from fraudshield.main import create_app


def run_benchmark(n_requests: int = 100) -> None:
    payload = {
        "Time": 42_000.0,
        "Amount": 125.50,
        "currency": "USD",
        "account_id": "acct_bench",
        "device_id": "dev_bench",
        **{f"V{i}": 0.1 for i in range(1, 29)},
    }
    headers = {"X-API-Key": "dev-analyst-key-change-me"}

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            settings=Settings(
                LOCAL_DB_PATH=f"{tmp}/bench.db",
                RATE_LIMIT_PER_MINUTE=10_000,
            )
        )
        with TestClient(app) as client:
            # Warmup
            client.post("/api/v1/detect", json=payload, headers=headers)

            latencies_ms: list[float] = []
            t_start = time.perf_counter()
            for _ in range(n_requests):
                t0 = time.perf_counter()
                res = client.post("/api/v1/detect", json=payload, headers=headers)
                assert res.status_code == 200
                latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            total_s = time.perf_counter() - t_start

    latencies_ms.sort()
    p50 = statistics.median(latencies_ms)
    p95 = latencies_ms[int(0.95 * len(latencies_ms)) - 1]
    p99 = latencies_ms[int(0.99 * len(latencies_ms)) - 1]
    rps = n_requests / total_s
    print(
        f"Benchmark ({n_requests} requests): "
        f"p50={p50:.2f}ms | p95={p95:.2f}ms | p99={p99:.2f}ms | throughput={rps:.1f} req/s"
    )


if __name__ == "__main__":
    run_benchmark()
