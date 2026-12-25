"""Dataset loading, validation, synthetic scenario generation, and chronological splitting.

Keeps public dataset evaluation strictly separate from synthetic scenario evaluation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from ml.features import BASE_COLUMNS

REQUIRED_COLUMNS: list[str] = [*BASE_COLUMNS, "Class"]


@dataclass(frozen=True)
class ChronologicalSplit:
    """Leak-free temporal train / validation / test split."""

    train: pd.DataFrame
    val: pd.DataFrame
    test: pd.DataFrame
    source_label: Literal["PUBLIC", "SYNTHETIC"]


def validate_dataset(df: pd.DataFrame) -> pd.DataFrame:
    """Validate required columns, types, and absence of NaNs/infinities."""
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Dataset missing required columns: {missing}")

    clean = df.copy()
    numeric_cols = REQUIRED_COLUMNS
    for col in numeric_cols:
        clean[col] = pd.to_numeric(clean[col], errors="coerce")

    if clean[numeric_cols].isna().any().any():
        bad_cols = clean[numeric_cols].columns[clean[numeric_cols].isna().any()].tolist()
        raise ValueError(f"Dataset contains NaN/non-numeric values in columns: {bad_cols}")

    if not np.isfinite(clean[numeric_cols].to_numpy()).all():
        raise ValueError("Dataset contains infinite values.")

    raw_class = clean["Class"].to_numpy()
    if not np.all(np.isin(raw_class, [0, 1])):
        raise ValueError("Target column 'Class' must contain only 0 and 1.")
    clean["Class"] = clean["Class"].astype(int)

    return clean.sort_values("Time", kind="mergesort").reset_index(drop=True)


def load_public_dataset(csv_path: str | Path) -> pd.DataFrame:
    """Load and validate a public fraud CSV (e.g. Kaggle creditcard.csv)."""
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(
            f"Public dataset not found at '{path}'. "
            "Place Kaggle creditcard.csv there or run with synthetic scenarios only."
        )
    df = pd.read_csv(path)
    return validate_dataset(df)


def generate_synthetic_dataset(
    n_samples: int = 30_000,
    fraud_rate: float = 0.018,
    seed: int = 42,
    output_path: str | Path | None = None,
) -> pd.DataFrame:
    """Generate a clearly-labeled synthetic transaction dataset with non-trivial overlap.

    Includes:
    - Legitimate baseline transactions across 48 hours (0..172,800s)
    - Known-pattern fraud (shifted PCA components + elevated amounts, with realistic noise)
    - Controlled zero-day anomalies (unusual PCA/amount combinations)
    """
    if n_samples < 20:
        raise ValueError("n_samples must be at least 20.")
    if not (0.0 < fraud_rate < 0.5):
        raise ValueError("fraud_rate must be strictly between 0.0 and 0.5.")

    rng = np.random.default_rng(seed)

    time_vals = np.sort(rng.uniform(0, 172_800, size=n_samples))
    n_fraud = max(10, int(n_samples * fraud_rate))
    labels = np.zeros(n_samples, dtype=int)

    # Isolate zero-day anomalies strictly in the final 15% chronological test window
    # so chronological_split(0.70, 0.15) never leaks zero-day patterns into train/val.
    test_start = int(n_samples * 0.85)
    test_pool = np.arange(test_start, n_samples)
    known_split = int(n_fraud * 0.75)
    n_zeroday = min(len(test_pool), max(1, n_fraud - known_split))
    n_known = min(n_samples - n_zeroday, max(1, n_fraud - n_zeroday))

    zeroday_idx = rng.choice(test_pool, size=n_zeroday, replace=False)
    remaining_pool = np.setdiff1d(np.arange(n_samples), zeroday_idx, assume_unique=True)
    known_idx = rng.choice(remaining_pool, size=n_known, replace=False)
    labels[known_idx] = 1
    labels[zeroday_idx] = 1

    # Baseline legitimate PCA features (standard normal with mild variance differences)
    pca = rng.normal(loc=0.0, scale=1.0, size=(n_samples, 28))
    amounts = np.exp(rng.normal(loc=3.6, scale=1.1, size=n_samples))  # median ~ $36

    # Known fraud pattern: subtle shifts in V1, V2, V4, V11, V12, V14, V17
    pca[known_idx, 0] += rng.normal(-1.8, 1.1, size=len(known_idx))   # V1
    pca[known_idx, 1] += rng.normal(1.6, 1.0, size=len(known_idx))    # V2
    pca[known_idx, 3] += rng.normal(2.1, 1.2, size=len(known_idx))    # V4
    pca[known_idx, 10] += rng.normal(1.9, 1.1, size=len(known_idx))   # V11
    pca[known_idx, 13] += rng.normal(-2.4, 1.3, size=len(known_idx))  # V14
    pca[known_idx, 16] += rng.normal(-2.0, 1.2, size=len(known_idx))  # V17
    amounts[known_idx] = np.exp(rng.normal(loc=4.8, scale=1.3, size=len(known_idx)))

    # Zero-day anomaly pattern: unusual V7, V10, V20, V27 spikes & high amounts
    pca[zeroday_idx, 6] += rng.normal(3.8, 1.2, size=len(zeroday_idx))   # V7
    pca[zeroday_idx, 9] += rng.normal(-3.5, 1.2, size=len(zeroday_idx))  # V10
    pca[zeroday_idx, 19] += rng.normal(3.0, 1.0, size=len(zeroday_idx))  # V20
    amounts[zeroday_idx] = np.exp(rng.normal(loc=6.0, scale=0.9, size=len(zeroday_idx)))

    data: dict[str, np.ndarray] = {"Time": np.round(time_vals, 2)}
    for i in range(28):
        data[f"V{i + 1}"] = np.round(pca[:, i], 6)
    data["Amount"] = np.round(np.clip(amounts, 0.50, 20_000.0), 2)
    data["Class"] = labels

    df = validate_dataset(pd.DataFrame(data))
    df["data_source"] = "SYNTHETIC"
    pattern = np.full(n_samples, "LEGIT", dtype=object)
    pattern[known_idx] = "KNOWN"
    pattern[zeroday_idx] = "ZERODAY"
    # Map pattern along the same Time sort order as validate_dataset
    sort_order = np.argsort(np.round(time_vals, 2), kind="mergesort")
    df["fraud_pattern"] = pattern[sort_order]

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out, index=False)

    return df


def chronological_split(
    df: pd.DataFrame,
    source_label: Literal["PUBLIC", "SYNTHETIC"],
    train_frac: float = 0.70,
    val_frac: float = 0.15,
) -> ChronologicalSplit:
    """Split dataset strictly chronologically by Time (train -> val -> test)."""
    if not (0.0 < train_frac < 1.0 and 0.0 < val_frac < 1.0 and train_frac + val_frac < 1.0):
        raise ValueError("train_frac and val_frac must be positive and sum to < 1.0.")

    ordered = df.sort_values("Time", kind="mergesort").reset_index(drop=True)
    n = len(ordered)
    train_end = int(n * train_frac)
    val_end = int(n * (train_frac + val_frac))

    return ChronologicalSplit(
        train=ordered.iloc[:train_end].reset_index(drop=True),
        val=ordered.iloc[train_end:val_end].reset_index(drop=True),
        test=ordered.iloc[val_end:].reset_index(drop=True),
        source_label=source_label,
    )


def audit_dataset(df: pd.DataFrame, source_label: Literal["PUBLIC", "SYNTHETIC"]) -> dict[str, Any]:
    """Produce a structured pre-training data quality & distribution summary."""
    n_rows, n_cols = df.shape
    n_fraud = int((df["Class"] == 1).sum())
    n_legit = int((df["Class"] == 0).sum())
    return {
        "data_source": source_label,
        "rows": int(n_rows),
        "columns": int(n_cols),
        "fraud_count": n_fraud,
        "legit_count": n_legit,
        "fraud_rate": round(n_fraud / n_rows, 6) if n_rows else 0.0,
        "null_count": int(df[REQUIRED_COLUMNS].isna().sum().sum()),
        "time_min": float(df["Time"].min()),
        "time_max": float(df["Time"].max()),
        "amount_min": float(df["Amount"].min()),
        "amount_median": float(df["Amount"].median()),
        "amount_max": float(df["Amount"].max()),
    }
