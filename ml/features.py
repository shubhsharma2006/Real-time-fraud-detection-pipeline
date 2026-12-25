"""Canonical feature engineering contract shared between offline training and online inference.

Keeping all feature math in this single module prevents training-serving skew.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd

RAW_PCA_COLUMNS: list[str] = [f"V{i}" for i in range(1, 29)]
BASE_COLUMNS: list[str] = ["Time", *RAW_PCA_COLUMNS, "Amount"]
ENGINEERED_COLUMNS: list[str] = ["hour", "log_amount", "amount_z", "V1_logA", "V2_amtZ"]
FEATURE_ORDER: list[str] = [*BASE_COLUMNS, *ENGINEERED_COLUMNS]

CURRENCY_TO_USD_RATES: dict[str, float] = {
    "USD": 1.0,
    "EUR": 1.08,
    "GBP": 1.27,
    "INR": 0.012,
    "CAD": 0.74,
    "AUD": 0.66,
}


@dataclass(frozen=True)
class FeatureStats:
    """Statistics fitted strictly on the chronological training split."""

    amount_mean: float
    amount_std: float

    def to_dict(self) -> dict[str, float]:
        return {"amount_mean": self.amount_mean, "amount_std": self.amount_std}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FeatureStats:
        return cls(
            amount_mean=float(data["amount_mean"]),
            amount_std=float(data["amount_std"]),
        )


def normalize_amount_to_usd(amount: float | pd.Series, currency: str | pd.Series = "USD") -> Any:
    """Convert transaction amount to USD using configured FX rates."""
    if isinstance(amount, pd.Series):
        if isinstance(currency, pd.Series):
            rates = currency.str.upper().map(CURRENCY_TO_USD_RATES).fillna(1.0)
        else:
            rates = CURRENCY_TO_USD_RATES.get(str(currency).upper(), 1.0)
        return amount.astype(float) * rates
    rate = CURRENCY_TO_USD_RATES.get(str(currency).upper(), 1.0)
    return float(amount) * rate


def fit_feature_stats(df_train: pd.DataFrame) -> FeatureStats:
    """Compute amount mean/std strictly from training data to prevent data leakage."""
    amounts = df_train["Amount"].astype(float)
    if "currency" in df_train.columns:
        amounts = normalize_amount_to_usd(amounts, df_train["currency"])
    mean_val = float(amounts.mean())
    std_val = float(amounts.std(ddof=0))
    if std_val < 1e-6:
        std_val = 1.0
    return FeatureStats(amount_mean=mean_val, amount_std=std_val)


def transform_features(df: pd.DataFrame, stats: FeatureStats) -> pd.DataFrame:
    """Compute canonical features in exact FEATURE_ORDER."""
    work = df.copy()
    if "currency" in work.columns:
        work["Amount"] = normalize_amount_to_usd(work["Amount"], work["currency"])

    amount = np.maximum(work["Amount"].astype(float), 0.0)
    time_sec = np.maximum(work["Time"].astype(float), 0.0)

    work["hour"] = ((time_sec // 3600) % 24).astype(int)
    work["log_amount"] = np.log1p(amount)
    work["amount_z"] = (amount - stats.amount_mean) / stats.amount_std
    work["V1_logA"] = work["V1"].astype(float) * work["log_amount"]
    work["V2_amtZ"] = work["V2"].astype(float) * work["amount_z"]

    return work[FEATURE_ORDER].astype(float)


def compute_schema_hash() -> str:
    """Deterministic hash of FEATURE_ORDER to detect training-serving schema drift."""
    payload = json.dumps(FEATURE_ORDER, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]


def compute_offline_rule_scores(df: pd.DataFrame) -> np.ndarray:
    """Evaluate deterministic amount and odd-hour rules offline matching RuleEngineService."""
    amounts = df["Amount"].astype(float)
    if "currency" in df.columns:
        amounts = normalize_amount_to_usd(amounts, df["currency"])
    hours = ((np.maximum(df["Time"].astype(float), 0.0) // 3600) % 24).astype(int)

    scores = np.zeros(len(df), dtype=float)
    scores += np.where(amounts > 5000.0, 0.40, 0.0)
    scores += np.where(amounts > 25000.0, 0.55, 0.0)
    scores += np.where((hours >= 0) & (hours <= 4) & (amounts > 1500.0), 0.35, 0.0)
    return np.clip(scores, 0.0, 1.0)
