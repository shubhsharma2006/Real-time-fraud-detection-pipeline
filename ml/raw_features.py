"""Canonical raw-payment feature contract (non-PCA, ML-02 & ML-09).

Defines explicit UTC timestamp semantics and payment-gateway features
(amount, currency, UTC hour/weekend, velocity, device/IP fan-out, payment method, tier)
without requiring Kaggle ULB PCA components V1..V28.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any

import pandas as pd

from ml.features import CURRENCY_TO_USD_RATES

RAW_FEATURE_ORDER: list[str] = [
    "amount_usd",
    "log_amount_usd",
    "utc_hour",
    "is_night_utc",
    "is_weekend",
    "acct_tx_count_5m",
    "device_distinct_accounts_1h",
    "ip_distinct_accounts_1h",
    "payment_method_risk",
    "customer_tier_code",
    "amount_to_balance_ratio",
    "balance_zeroed_out",
    "amount_to_orig_avg_ratio",
    "is_new_recipient",
]

PAYMENT_METHOD_RISK: dict[str, float] = {
    "card": 0.25,
    "virtual_card": 0.55,
    "crypto": 0.75,
    "wire": 0.45,
    "ach": 0.15,
    "wallet": 0.30,
}

CUSTOMER_TIER_CODE: dict[str, float] = {
    "standard": 0.0,
    "premium": 1.0,
    "enterprise": 2.0,
}


def compute_raw_schema_hash() -> str:
    """Return a SHA-256 fingerprint of RAW_FEATURE_ORDER."""
    return hashlib.sha256(json.dumps(RAW_FEATURE_ORDER).encode("utf-8")).hexdigest()[:16]


def normalize_utc_timestamp(ts: datetime | str) -> datetime:
    """Parse and normalize a transaction timestamp strictly to UTC."""
    if isinstance(ts, str):
        parsed = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    elif isinstance(ts, datetime):
        parsed = ts
    else:
        raise ValueError("timestamp_utc must be a datetime or ISO-8601 string.")

    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def transform_raw_payment_features(
    *,
    amount: float,
    currency: str,
    timestamp_utc: datetime | str,
    acct_tx_count_5m: int = 1,
    device_distinct_accounts_1h: int = 1,
    ip_distinct_accounts_1h: int = 1,
    payment_method: str = "card",
    customer_tier: str = "standard",
    old_balance: float = 0.0,
    acct_avg_amount: float = 0.0,
    is_new_recipient: float = 1.0,
) -> pd.DataFrame:
    """Build a single-row DataFrame matching RAW_FEATURE_ORDER."""
    if amount <= 0.0 or not math.isfinite(amount):
        raise ValueError("amount must be finite and > 0.")

    dt = normalize_utc_timestamp(timestamp_utc)
    fx = CURRENCY_TO_USD_RATES.get(currency.upper(), 1.0)
    amount_usd = float(amount) * fx
    utc_hour = float(dt.hour)
    is_night_utc = 1.0 if 0 <= dt.hour <= 4 else 0.0
    is_weekend = 1.0 if dt.weekday() >= 5 else 0.0
    old_bal = max(0.0, float(old_balance))
    amount_to_bal = (amount_usd / (old_bal + 1.0)) if old_bal > 0.0 else 0.0
    balance_zeroed = 1.0 if (old_bal > 0.0 and amount_usd >= old_bal * 0.99) else 0.0
    avg_amt = float(acct_avg_amount) if acct_avg_amount > 0.0 else amount_usd
    amount_to_avg = amount_usd / (avg_amt + 1.0)

    row: dict[str, Any] = {
        "amount_usd": round(amount_usd, 4),
        "log_amount_usd": round(math.log1p(amount_usd), 6),
        "utc_hour": utc_hour,
        "is_night_utc": is_night_utc,
        "is_weekend": is_weekend,
        "acct_tx_count_5m": float(max(1, acct_tx_count_5m)),
        "device_distinct_accounts_1h": float(max(1, device_distinct_accounts_1h)),
        "ip_distinct_accounts_1h": float(max(1, ip_distinct_accounts_1h)),
        "payment_method_risk": PAYMENT_METHOD_RISK.get(payment_method.lower(), 0.35),
        "customer_tier_code": CUSTOMER_TIER_CODE.get(customer_tier.lower(), 0.0),
        "amount_to_balance_ratio": round(min(amount_to_bal, 100.0), 6),
        "balance_zeroed_out": balance_zeroed,
        "amount_to_orig_avg_ratio": round(min(amount_to_avg, 100.0), 6),
        "is_new_recipient": float(1.0 if is_new_recipient else 0.0),
    }
    return pd.DataFrame([row], columns=RAW_FEATURE_ORDER)
