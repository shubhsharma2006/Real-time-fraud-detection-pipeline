"""Unit tests for Phase 1 ML foundation (features, chronological split, training, evaluation)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.data_loader import chronological_split, generate_synthetic_dataset, validate_dataset
from ml.evaluate import evaluate_predictions, evaluate_temporal_drift, recall_at_capacity
from ml.features import FEATURE_ORDER, fit_feature_stats, transform_features
from ml.monitor_drift import compute_feature_drift, compute_psi, evaluate_challenger_promotion
from ml.raw_features import RAW_FEATURE_ORDER, transform_raw_payment_features
from ml.run_pipeline import run_pipeline
from ml.train_raw_pipeline import generate_synthetic_raw_dataset, run_raw_pipeline


def test_chronological_split_has_no_temporal_leakage() -> None:
    df = generate_synthetic_dataset(n_samples=1000, seed=7)
    split = chronological_split(df, source_label="SYNTHETIC")

    assert len(split.train) == 700
    assert len(split.val) == 150
    assert len(split.test) == 150
    assert split.train["Time"].max() <= split.val["Time"].min()
    assert split.val["Time"].max() <= split.test["Time"].min()


def test_feature_transform_matches_exact_order_and_fx() -> None:
    df = generate_synthetic_dataset(n_samples=100, seed=11)
    stats = fit_feature_stats(df)
    X = transform_features(df, stats)

    assert list(X.columns) == FEATURE_ORDER
    assert X.isna().sum().sum() == 0

    df_eur = df.iloc[:5].copy()
    df_eur["currency"] = "EUR"
    X_eur = transform_features(df_eur, stats)
    assert np.allclose(X_eur["Amount"].to_numpy(), df_eur["Amount"].to_numpy() * 1.08)


def test_evaluate_predictions_metrics_and_capacity() -> None:
    y_true = np.array([0] * 95 + [1] * 5)
    y_score = np.concatenate([np.linspace(0.01, 0.25, 95), np.linspace(0.75, 0.99, 5)])
    report = evaluate_predictions(y_true, y_score, source_label="SYNTHETIC")

    assert report["roc_auc"] == 1.0
    assert report["pr_auc"] == 1.0
    assert report["recall_at_top_5pct_capacity"] == 1.0
    assert report["at_block_threshold"]["fpr"] == 0.0


def test_end_to_end_pipeline_creates_verified_artifacts(tmp_path: Path) -> None:
    card = run_pipeline(
        version="v1.0.0-test",
        public_csv=str(tmp_path / "missing.csv"),
        artifacts_root=str(tmp_path / "artifacts"),
        synthetic_samples=1500,
    )

    out_dir = tmp_path / "artifacts" / "v1.0.0-test"
    for fname in (
        "supervised_ensemble.joblib",
        "anomaly_detector.joblib",
        "feature_stats.json",
        "fusion_config.json",
        "feature_order.json",
        "model_card.json",
    ):
        assert (out_dir / fname).exists()

    loaded_card = json.loads((out_dir / "model_card.json").read_text(encoding="utf-8"))
    assert loaded_card["trained_on"] == "SYNTHETIC"
    assert "synthetic_scenario_metrics" in loaded_card["evaluations"]
    assert "public_baseline_metrics" not in loaded_card["evaluations"]
    assert len(card["checksums_sha256"]) == 5


def test_validate_dataset_rejects_fractional_class_labels() -> None:
    df = generate_synthetic_dataset(n_samples=100, seed=5)
    df["Class"] = df["Class"].astype(float)
    df.loc[0, "Class"] = 0.7
    with pytest.raises(ValueError, match="only 0 and 1"):
        validate_dataset(df)


def test_generate_synthetic_dataset_validates_bounds() -> None:
    with pytest.raises(ValueError, match="n_samples"):
        generate_synthetic_dataset(n_samples=10)
    with pytest.raises(ValueError, match="fraud_rate"):
        generate_synthetic_dataset(n_samples=100, fraud_rate=0.8)


def test_evaluate_and_capacity_input_validation() -> None:
    y_true = np.array([0, 1, 0, 1])
    y_score = np.array([0.1, 0.9, 0.2, 0.8])

    with pytest.raises(ValueError, match="capacity_frac"):
        recall_at_capacity(y_true, y_score, 0.0)
    with pytest.raises(ValueError, match="capacity_frac"):
        recall_at_capacity(y_true, y_score, 1.5)
    with pytest.raises(ValueError, match="same length"):
        evaluate_predictions(y_true, np.array([0.1, 0.9]))
    with pytest.raises(ValueError, match="finite"):
        evaluate_predictions(y_true, np.array([0.1, np.nan, 0.2, 0.8]))
    with pytest.raises(ValueError, match="binary"):
        evaluate_predictions(np.array([0, 0.7, 0, 1]), y_score)
    with pytest.raises(ValueError, match="Thresholds"):
        evaluate_predictions(y_true, y_score, review_threshold=0.8, block_threshold=0.5)


def test_raw_payment_feature_contract_and_temporal_drift() -> None:
    raw_df = transform_raw_payment_features(
        amount=100.0,
        currency="EUR",
        timestamp_utc="2026-12-25T02:30:00Z",
        acct_tx_count_5m=3,
        payment_method="virtual_card",
        customer_tier="premium",
    )
    assert list(raw_df.columns) == RAW_FEATURE_ORDER
    assert raw_df.loc[0, "amount_usd"] == 108.0
    assert raw_df.loc[0, "utc_hour"] == 2.0
    assert raw_df.loc[0, "is_night_utc"] == 1.0

    t_vals = np.linspace(0.0, 100.0, 30)
    y_true = np.array([0, 0, 0, 0, 0, 0, 0, 0, 0, 1] * 3)
    y_score = np.array([0.05, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.9] * 3)
    windows = evaluate_temporal_drift(t_vals, y_true, y_score, n_windows=3)
    assert len(windows) == 3
    assert all(w["roc_auc"] == 1.0 for w in windows)


def test_raw_pipeline_psi_drift_and_challenger_gate(tmp_path: Path) -> None:
    card = run_raw_pipeline(
        version="raw_test_v1",
        artifacts_root=str(tmp_path / "artifacts"),
        synthetic_samples=1200,
    )
    assert card["feature_contract"] == "RAW_PAYMENT_V1"
    hist_path = tmp_path / "artifacts" / "raw_test_v1" / "baseline_histograms.json"
    assert hist_path.exists()
    histograms = json.loads(hist_path.read_text(encoding="utf-8"))

    # PSI is ~0 when comparing distribution against itself
    assert compute_psi(np.array([0.2, 0.3, 0.5]), np.array([0.2, 0.3, 0.5])) < 1e-6

    X_new, _, _ = generate_synthetic_raw_dataset(n_samples=300, seed=99)
    drift = compute_feature_drift(histograms, X_new)
    assert drift["overall_status"] in {"STABLE", "WARNING", "CRITICAL"}
    assert "amount_usd" in drift["features"]

    # Challenger promotion gate approves better model and rejects worse model
    champ = {"pr_auc": 0.50, "roc_auc": 0.90, "at_block_threshold": {"fpr": 0.005}}
    better = {"pr_auc": 0.62, "roc_auc": 0.94, "at_block_threshold": {"fpr": 0.004}}
    worse = {"pr_auc": 0.35, "roc_auc": 0.85, "at_block_threshold": {"fpr": 0.05}}
    assert evaluate_challenger_promotion(champ, better)["promote"] is True
    assert evaluate_challenger_promotion(champ, worse)["promote"] is False

    # Dollar-weighted recall & precision
    dw = evaluate_predictions(
        np.array([0, 1, 0, 1]),
        np.array([0.1, 0.9, 0.2, 0.3]),
        review_threshold=0.25,
        block_threshold=0.70,
        amounts=np.array([50.0, 900.0, 50.0, 100.0]),
    )
    assert dw["dollar_weighted_recall_at_block"] == 0.9
    assert dw["dollar_weighted_precision_at_block"] == 1.0
