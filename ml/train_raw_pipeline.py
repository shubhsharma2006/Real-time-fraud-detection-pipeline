"""End-to-end non-PCA raw-payment ML training pipeline (PaySim / raw logs -> RAW_FEATURE_ORDER).

Produces versioned artifacts in artifacts/raw_payment_v1/ with:
- Chronological 70/15/15 split by timestamp/step (zero future leakage)
- Logistic Regression baseline vs. RF + HistGB calibrated ensemble (TimeSeriesSplit)
- IsolationForest trained strictly on legitimate transactions
- SHA-256 checksums, baseline histograms for PSI drift monitoring, and temporal drift windows
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from ml.calibrate_fusion import calibrate_fusion_weights, compute_hybrid_scores
from ml.evaluate import evaluate_predictions, evaluate_temporal_drift
from ml.raw_features import RAW_FEATURE_ORDER, compute_raw_schema_hash
from ml.train_anomaly import train_anomaly_detector
from ml.train_supervised import train_baseline_logistic, train_supervised_ensemble

PAYSIM_TYPE_RISK: dict[str, float] = {
    "TRANSFER": 0.75,
    "CASH_OUT": 0.55,
    "DEBIT": 0.30,
    "PAYMENT": 0.25,
    "CASH_IN": 0.15,
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_baseline_histograms(X_train: pd.DataFrame, n_bins: int = 10) -> dict[str, dict[str, list[float]]]:
    """Capture quantile bin edges and expected proportions for PSI drift monitoring."""
    histograms: dict[str, dict[str, list[float]]] = {}
    for col in X_train.columns:
        vals = X_train[col].to_numpy(dtype=float)
        edges = np.unique(np.quantile(vals, np.linspace(0.0, 1.0, n_bins + 1)))
        if len(edges) < 2:
            edges = np.array([float(vals.min()) - 0.5, float(vals.max()) + 0.5])
        counts, _ = np.histogram(vals, bins=edges)
        props = (counts + 1e-6) / (counts.sum() + 1e-6 * len(counts))
        histograms[col] = {
            "edges": [round(float(e), 6) for e in edges],
            "proportions": [round(float(p), 6) for p in props],
        }
    return histograms


def load_paysim_as_raw_features(csv_path: str | Path, max_rows: int = 0) -> tuple[pd.DataFrame, pd.Series, np.ndarray]:
    """Load PaySim CSV (0 = all rows) and engineer RAW_FEATURE_ORDER strictly causally."""
    nrows = max_rows if max_rows and max_rows > 0 else None
    df = pd.read_csv(
        csv_path,
        nrows=nrows,
        usecols=["step", "type", "amount", "nameOrig", "oldbalanceOrg", "nameDest", "isFraud"],
    )
    required = {"step", "type", "amount", "nameOrig", "oldbalanceOrg", "nameDest", "isFraud"}
    missing = sorted(required - set(df.columns))
    if missing:
        raise ValueError(f"PaySim CSV missing required columns: {missing}")

    df = df.sort_values("step", kind="mergesort").reset_index(drop=True)
    steps = df["step"].to_numpy(dtype=float)
    amounts = np.clip(df["amount"].to_numpy(dtype=float), 0.0, 100_000_000.0)
    old_bal = np.clip(df["oldbalanceOrg"].to_numpy(dtype=float), 0.0, 100_000_000.0)
    utc_hour = np.mod(steps, 24.0)
    is_night = ((utc_hour >= 0.0) & (utc_hour <= 4.0)).astype(float)
    is_weekend = (np.mod(np.floor(steps / 24.0), 7.0) >= 5.0).astype(float)
    pm_risk = df["type"].astype(str).map(PAYSIM_TYPE_RISK).fillna(0.35).to_numpy(dtype=float)

    amount_to_bal = np.where(old_bal > 0.0, np.minimum(amounts / (old_bal + 1.0), 100.0), 0.0)
    balance_zeroed = ((old_bal > 0.0) & (amounts >= old_bal * 0.99)).astype(float)

    # Strictly causal (past-only) behavioral counters computed in chronological order
    orig_counts: dict[str, int] = defaultdict(int)
    orig_sum: dict[str, float] = defaultdict(float)
    dest_senders: dict[str, int] = defaultdict(int)
    orig_dests: dict[str, int] = defaultdict(int)
    seen_pairs: set[tuple[str, str]] = set()

    n = len(df)
    acct_tx_count = np.empty(n, dtype=float)
    dest_fanin = np.empty(n, dtype=float)
    orig_fanout = np.empty(n, dtype=float)
    amt_to_avg = np.empty(n, dtype=float)
    is_new_recip = np.empty(n, dtype=float)

    for i, (orig, dest, amt) in enumerate(zip(df["nameOrig"].to_numpy(), df["nameDest"].to_numpy(), amounts)):
        prev_cnt = orig_counts[orig]
        prev_avg = (orig_sum[orig] / prev_cnt) if prev_cnt > 0 else amt
        amt_to_avg[i] = min(amt / (prev_avg + 1.0), 100.0)
        orig_counts[orig] = prev_cnt + 1
        orig_sum[orig] += amt

        pair = (orig, dest)
        if pair in seen_pairs:
            is_new_recip[i] = 0.0
        else:
            seen_pairs.add(pair)
            is_new_recip[i] = 1.0
            dest_senders[dest] += 1
            orig_dests[orig] += 1

        acct_tx_count[i] = float(orig_counts[orig])
        dest_fanin[i] = float(dest_senders[dest])
        orig_fanout[i] = float(orig_dests[orig])

    X = pd.DataFrame(
        {
            "amount_usd": np.round(amounts, 4),
            "log_amount_usd": np.round(np.log1p(amounts), 6),
            "utc_hour": utc_hour,
            "is_night_utc": is_night,
            "is_weekend": is_weekend,
            "acct_tx_count_5m": acct_tx_count,
            "device_distinct_accounts_1h": dest_fanin,
            "ip_distinct_accounts_1h": orig_fanout,
            "payment_method_risk": pm_risk,
            "customer_tier_code": np.zeros(n, dtype=float),
            "amount_to_balance_ratio": np.round(amount_to_bal, 6),
            "balance_zeroed_out": balance_zeroed,
            "amount_to_orig_avg_ratio": np.round(amt_to_avg, 6),
            "is_new_recipient": is_new_recip,
        },
        columns=RAW_FEATURE_ORDER,
    )
    y = df["isFraud"].astype(int)
    return X, y, steps


def generate_synthetic_raw_dataset(n_samples: int = 10_000, fraud_rate: float = 0.02, seed: int = 42) -> tuple[pd.DataFrame, pd.Series, np.ndarray]:
    """Synthetic fallback matching RAW_FEATURE_ORDER strictly for offline CI/unit tests."""
    rng = np.random.default_rng(seed)
    steps = np.sort(rng.integers(1, 720, size=n_samples)).astype(float)
    labels = np.zeros(n_samples, dtype=int)
    n_fraud = max(20, int(n_samples * fraud_rate))
    fraud_idx = rng.choice(n_samples, size=n_fraud, replace=False)
    labels[fraud_idx] = 1

    amounts = np.exp(rng.normal(4.2, 1.3, size=n_samples))
    amounts[fraud_idx] = np.exp(rng.normal(7.5, 1.0, size=n_fraud))
    utc_hour = np.mod(steps, 24.0)
    is_night = ((utc_hour >= 0.0) & (utc_hour <= 4.0)).astype(float)
    is_weekend = (np.mod(np.floor(steps / 24.0), 7.0) >= 5.0).astype(float)
    pm_risk = rng.choice([0.15, 0.25, 0.30, 0.55, 0.75], size=n_samples, p=[0.2, 0.4, 0.1, 0.2, 0.1])
    pm_risk[fraud_idx] = rng.choice([0.55, 0.75], size=n_fraud, p=[0.4, 0.6])
    acct_cnt = rng.integers(1, 4, size=n_samples).astype(float)
    acct_cnt[fraud_idx] = rng.integers(4, 10, size=n_fraud).astype(float)
    dev_fan = rng.integers(1, 3, size=n_samples).astype(float)
    dev_fan[fraud_idx] = rng.integers(2, 6, size=n_fraud).astype(float)
    ip_fan = rng.integers(1, 3, size=n_samples).astype(float)

    amt_to_bal = rng.uniform(0.01, 0.5, size=n_samples)
    amt_to_bal[fraud_idx] = rng.uniform(0.85, 1.0, size=n_fraud)
    bal_zero = (amt_to_bal >= 0.99).astype(float)
    amt_to_avg = np.clip(np.exp(rng.normal(0.0, 0.5, size=n_samples)), 0.1, 100.0)
    amt_to_avg[fraud_idx] = np.clip(np.exp(rng.normal(2.2, 0.7, size=n_fraud)), 1.0, 100.0)
    is_new_recip = rng.choice([0.0, 1.0], size=n_samples, p=[0.4, 0.6])
    is_new_recip[fraud_idx] = rng.choice([0.0, 1.0], size=n_fraud, p=[0.1, 0.9])

    X = pd.DataFrame(
        {
            "amount_usd": np.round(amounts, 4),
            "log_amount_usd": np.round(np.log1p(amounts), 6),
            "utc_hour": utc_hour,
            "is_night_utc": is_night,
            "is_weekend": is_weekend,
            "acct_tx_count_5m": acct_cnt,
            "device_distinct_accounts_1h": dev_fan,
            "ip_distinct_accounts_1h": ip_fan,
            "payment_method_risk": pm_risk,
            "customer_tier_code": np.zeros(n_samples, dtype=float),
            "amount_to_balance_ratio": np.round(amt_to_bal, 6),
            "balance_zeroed_out": bal_zero,
            "amount_to_orig_avg_ratio": np.round(amt_to_avg, 6),
            "is_new_recipient": is_new_recip,
        },
        columns=RAW_FEATURE_ORDER,
    )
    return X, pd.Series(labels, name="isFraud"), steps


def run_raw_pipeline(
    version: str = "raw_payment_v1",
    paysim_csv: str | None = None,
    artifacts_root: str = "artifacts",
    max_rows: int = 0,
    synthetic_samples: int = 10_000,
    train_neg_ratio: int = 50,
    drop_balance_features: bool = False,
) -> dict[str, Any]:
    """Train, calibrate, evaluate, and package the non-PCA raw-payment model."""
    out_dir = Path(artifacts_root) / version
    out_dir.mkdir(parents=True, exist_ok=True)

    if paysim_csv and Path(paysim_csv).exists():
        X, y, steps = load_paysim_as_raw_features(paysim_csv, max_rows=max_rows)
        source_label = "PAYSIM_PUBLIC"
    else:
        X, y, steps = generate_synthetic_raw_dataset(n_samples=synthetic_samples)
        source_label = "RAW_SYNTHETIC"

    if drop_balance_features:
        X = X.copy()
        X["amount_to_balance_ratio"] = 0.0
        X["balance_zeroed_out"] = 0.0

    n = len(X)
    train_end = int(n * 0.70)
    val_end = int(n * 0.85)
    X_train, y_train = X.iloc[:train_end].reset_index(drop=True), y.iloc[:train_end].reset_index(drop=True)
    X_val, y_val = X.iloc[train_end:val_end].reset_index(drop=True), y.iloc[train_end:val_end].reset_index(drop=True)
    X_test, y_test = X.iloc[val_end:].reset_index(drop=True), y.iloc[val_end:].reset_index(drop=True)
    steps_test = steps[val_end:]

    # Train-only majority downsampling (preserves chronological order; val & test stay 100% un-sampled!)
    if train_neg_ratio > 0:
        pos_idx = np.flatnonzero(y_train.to_numpy() == 1)
        neg_idx = np.flatnonzero(y_train.to_numpy() == 0)
        max_neg = len(pos_idx) * train_neg_ratio
        if len(pos_idx) > 0 and len(neg_idx) > max_neg:
            rng = np.random.default_rng(42)
            keep_neg = rng.choice(neg_idx, size=max_neg, replace=False)
            keep_idx = np.sort(np.concatenate([pos_idx, keep_neg]))
            X_train = X_train.iloc[keep_idx].reset_index(drop=True)
            y_train = y_train.iloc[keep_idx].reset_index(drop=True)

    print(f"[Raw ML Pipeline] Source={source_label} (train={len(X_train)}, val={len(X_val)}, test={len(X_test)}, "
          f"frauds_train={int(y_train.sum())}, frauds_val={int(y_val.sum())}, frauds_test={int(y_test.sum())})")

    baseline_lr = train_baseline_logistic(X_train, y_train)
    supervised_model = train_supervised_ensemble(X_train, y_train)
    anomaly_bundle = train_anomaly_detector(X_train, y_train, X_val)

    s_val = supervised_model.predict_proba(X_val)[:, 1]
    a_val = anomaly_bundle.score_samples(X_val)
    e_val = np.zeros(len(X_val), dtype=float)
    fusion_cfg = calibrate_fusion_weights(
        s_val=s_val,
        a_val=a_val,
        e_val=e_val,
        y_val=y_val.to_numpy(),
        source_label=source_label,
    )

    lr_test = baseline_lr.predict_proba(X_test)[:, 1]
    s_test = supervised_model.predict_proba(X_test)[:, 1]
    a_test = anomaly_bundle.score_samples(X_test)
    e_test = np.zeros(len(X_test), dtype=float)
    fused_test = compute_hybrid_scores(
        s_test,
        a_test,
        e_test,
        w_supervised=fusion_cfg.w_supervised,
        w_anomaly=fusion_cfg.w_anomaly,
        w_rule=fusion_cfg.w_rule,
        anomaly_escalation_threshold=fusion_cfg.anomaly_escalation_threshold,
        anomaly_escalation_scale=fusion_cfg.anomaly_escalation_scale,
    )

    eval_block = {
        "logistic_baseline": evaluate_predictions(
            y_test.to_numpy(), lr_test, fusion_cfg.review_threshold, fusion_cfg.block_threshold, source_label
        ),
        "supervised_only": evaluate_predictions(
            y_test.to_numpy(), s_test, fusion_cfg.review_threshold, fusion_cfg.block_threshold, source_label
        ),
        "anomaly_only": evaluate_predictions(
            y_test.to_numpy(), a_test, fusion_cfg.review_threshold, fusion_cfg.block_threshold, source_label
        ),
        "hybrid_ml_fusion": evaluate_predictions(
            y_test.to_numpy(), fused_test, fusion_cfg.review_threshold, fusion_cfg.block_threshold, source_label
        ),
        "temporal_drift_windows": evaluate_temporal_drift(
            steps_test, y_test.to_numpy(), fused_test, 3, fusion_cfg.review_threshold, fusion_cfg.block_threshold, source_label
        ),
    }

    sup_path = out_dir / "supervised_ensemble.joblib"
    anom_path = out_dir / "anomaly_detector.joblib"
    fusion_path = out_dir / "fusion_config.json"
    order_path = out_dir / "feature_order.json"
    hist_path = out_dir / "baseline_histograms.json"

    joblib.dump(supervised_model, sup_path)
    joblib.dump(anomaly_bundle, anom_path)
    fusion_path.write_text(json.dumps(fusion_cfg.to_dict(), indent=2), encoding="utf-8")
    order_path.write_text(json.dumps(RAW_FEATURE_ORDER, indent=2), encoding="utf-8")
    hist_path.write_text(json.dumps(_build_baseline_histograms(X_train), indent=2), encoding="utf-8")

    checksums = {p.name: _sha256_file(p) for p in (sup_path, anom_path, fusion_path, order_path, hist_path)}

    model_card = {
        "model_version": version,
        "feature_contract": "RAW_PAYMENT_V1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "trained_on": source_label,
        "data_audit": {
            "rows": int(n),
            "fraud_count": int(y.sum()),
            "fraud_rate": round(float(y.mean()), 6),
        },
        "schema_hash": compute_raw_schema_hash(),
        "feature_count": len(RAW_FEATURE_ORDER),
        "fusion_config": fusion_cfg.to_dict(),
        "checksums_sha256": checksums,
        "evaluations": {"raw_payment_metrics": eval_block},
    }
    (out_dir / "model_card.json").write_text(json.dumps(model_card, indent=2), encoding="utf-8")
    print(f"[Raw ML Pipeline] Saved artifacts to {out_dir}")
    return model_card


def main() -> None:
    parser = argparse.ArgumentParser(description="FraudShield AI Non-PCA Raw-Payment ML Pipeline")
    parser.add_argument("--version", default="raw_payment_v1")
    parser.add_argument("--paysim-csv", default=None)
    parser.add_argument("--artifacts-root", default="artifacts")
    parser.add_argument("--max-rows", type=int, default=0)
    parser.add_argument("--synthetic-samples", type=int, default=10_000)
    parser.add_argument("--train-neg-ratio", type=int, default=50)
    parser.add_argument("--drop-balance-features", action="store_true")
    args = parser.parse_args()

    card = run_raw_pipeline(
        version=args.version,
        paysim_csv=args.paysim_csv,
        artifacts_root=args.artifacts_root,
        max_rows=args.max_rows,
        synthetic_samples=args.synthetic_samples,
        train_neg_ratio=args.train_neg_ratio,
        drop_balance_features=args.drop_balance_features,
    )
    print(json.dumps(card["evaluations"], indent=2))


if __name__ == "__main__":
    main()
