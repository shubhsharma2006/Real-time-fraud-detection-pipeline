"""Configurable transaction stream producer for FraudShield AI (/api/v1/detect)."""

from __future__ import annotations

import argparse
import random
import time
import uuid

import requests


def build_transaction(scenario: str | None = None) -> dict[str, object]:
    """Generate a realistic transaction payload across normal, fraud, or anomaly scenarios."""
    if scenario is None:
        scenario = random.choices(
            ["normal", "known_fraud", "anomaly", "odd_hour_high"],
            weights=[0.78, 0.08, 0.07, 0.07],
        )[0]

    pca = {f"V{i}": round(random.gauss(0, 0.9), 4) for i in range(1, 29)}
    txn_time = round(random.uniform(25_200, 79_200), 2)
    amount = round(random.uniform(10, 350), 2)
    currency = random.choice(["USD", "USD", "EUR", "GBP"])
    account_id = f"acct_{random.randint(100, 125)}"
    device_id = f"dev_{random.randint(100, 125)}"

    if scenario == "known_fraud":
        pca.update({"V1": -2.5, "V2": 2.2, "V4": 2.7, "V11": 2.1, "V14": -3.0, "V17": -2.5})
        amount = round(random.uniform(350, 1800), 2)
    elif scenario == "anomaly":
        pca.update({"V7": 4.4, "V10": -4.0, "V20": 3.5})
        amount = round(random.uniform(1200, 4800), 2)
    elif scenario == "odd_hour_high":
        txn_time = round(random.uniform(0, 14_000), 2)
        amount = round(random.uniform(2000, 7500), 2)

    return {
        "idempotency_key": f"sim-{uuid.uuid4()}",
        "Time": txn_time,
        "Amount": amount,
        "currency": currency,
        "account_id": account_id,
        "device_id": device_id,
        "payment_method": "card",
        "merchant_id": f"merch_{random.randint(1, 20)}",
        "ip_address": f"10.0.{random.randint(1, 10)}.{random.randint(1, 254)}",
        "customer_tier": "standard",
        **pca,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="FraudShield AI Stream Producer")
    parser.add_argument("--url", default="http://127.0.0.1:8001/api/v1/detect")
    parser.add_argument("--api-key", default="dev-analyst-key-change-me")
    parser.add_argument("--interval", type=float, default=1.5, help="Seconds between requests")
    parser.add_argument("--count", type=int, default=0, help="0 = infinite")
    args = parser.parse_args()

    headers = {"X-API-Key": args.api_key}
    sent = 0
    while args.count == 0 or sent < args.count:
        payload = build_transaction()
        try:
            resp = requests.post(args.url, json=payload, headers=headers, timeout=5)
            body = resp.json()
            print(
                f"[{sent + 1}] {resp.status_code} | decision={body.get('decision')} "
                f"| risk={body.get('final_risk_score')} | latency={body.get('latency_ms')}ms"
            )
        except Exception as exc:
            print(f"[{sent + 1}] ERROR: {exc}")
        sent += 1
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
