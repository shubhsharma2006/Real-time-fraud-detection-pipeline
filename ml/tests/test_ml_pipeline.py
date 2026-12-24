"""Unit tests for Phase 1 ML foundation (features, chronological split, training, evaluation)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from ml.data_loader import chronological_split, generate_synthetic_dataset
from ml.evaluate import evaluate_predictions
from ml.features import FEATURE_ORDER, fit_feature_stats, transform_features
from ml.run_pipeline import run_pipeline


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
