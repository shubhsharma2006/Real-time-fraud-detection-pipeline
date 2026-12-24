"""Concurrent async load test runner for FraudShield AI (/api/v1/detect)."""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time

import httpx


def _sample_payload() -> dict[str, object]:
    return {
        "Time": 42_000.0,
        "Amount": 145.0,
        "currency": "USD",
        "account_id": "acct_load",
        "device_id": "dev_load",
        **{f"V{i}": 0.05 for i in range(1, 29)},
    }


async def _run_level(
    base_url: str,
    headers: dict[str, str],
    concurrency: int,
    total_requests: int,
) -> dict[str, float | int]:
    sem = asyncio.Semaphore(concurrency)
    latencies_ms: list[float] = []
    errors = 0
    degraded = 0
    payload = _sample_payload()

    async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as client:
        # Warmup
        await client.post("/api/v1/detect", json=payload, headers=headers)

        async def _one() -> None:
            nonlocal errors, degraded
            async with sem:
                t0 = time.perf_counter()
                try:
                    resp = await client.post("/api/v1/detect", json=payload, headers=headers)
                    lat = (time.perf_counter() - t0) * 1000.0
                    latencies_ms.append(lat)
                    if resp.status_code != 200:
                        errors += 1
                    elif resp.json().get("degraded"):
                        degraded += 1
                except Exception:
                    errors += 1

        t_start = time.perf_counter()
        await asyncio.gather(*(_one() for _ in range(total_requests)))
        elapsed = time.perf_counter() - t_start

    latencies_ms.sort()
    n = len(latencies_ms)
    return {
        "concurrency": concurrency,
        "requests": total_requests,
        "errors": errors,
        "degraded": degraded,
        "p50_ms": round(statistics.median(latencies_ms), 2) if n else 0.0,
        "p95_ms": round(latencies_ms[int(0.95 * n) - 1], 2) if n else 0.0,
        "p99_ms": round(latencies_ms[int(0.99 * n) - 1], 2) if n else 0.0,
        "rps": round(total_requests / elapsed, 2) if elapsed > 0 else 0.0,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="FraudShield Concurrent Load Tester")
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--api-key", default="dev-analyst-key-change-me")
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--levels", default="5,15,30", help="Comma-separated concurrency levels")
    args = parser.parse_args()

    headers = {"X-API-Key": args.api_key}
    for lvl in (int(x.strip()) for x in args.levels.split(",") if x.strip()):
        res = await _run_level(args.url, headers, concurrency=lvl, total_requests=args.requests)
        print(
            f"concurrency={res['concurrency']:>2} | reqs={res['requests']} | "
            f"p50={res['p50_ms']}ms | p95={res['p95_ms']}ms | p99={res['p99_ms']}ms | "
            f"rps={res['rps']} | errors={res['errors']} | degraded={res['degraded']}"
        )


if __name__ == "__main__":
    asyncio.run(main())
