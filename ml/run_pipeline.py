"""End-to-end Phase 1 ML pipeline CLI.

Trains Supervised Ensemble + IsolationForest Anomaly Detector, calibrates fusion weights,
evaluates Public and Synthetic splits separately, and writes versioned artifacts + SHA-256 manifest.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np

from ml.calibrate_fusion import calibrate_fusion_weights, compute_hybrid_scores
from ml.data_loader import (
    ChronologicalSplit,
    audit_dataset,
    chronological_split,
    generate_synthetic_dataset,
    load_public_dataset,
)
from ml.evaluate import evaluate_predictions, evaluate_temporal_drift
from ml.features import (
    FEATURE_ORDER,
    compute_offline_rule_scores,
    compute_schema_hash,
    fit_feature_stats,
    transform_features,
)
from ml.train_anomaly import train_anomaly_detector
from ml.train_supervised import train_baseline_logistic, train_supervised_ensemble


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_pipeline(
    version: str = "v1.0.0",
    public_csv: str = "data/raw/creditcard.csv",
    artifacts_root: str = "artifacts",
    synthetic_samples: int = 20_000,
) -> dict[str, Any]:
    """Execute full Phase 1 training, evaluation, and artifact packaging."""
    out_dir = Path(artifacts_root) / version
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Load datasets (Public baseline if present + Controlled Synthetic scenarios)
    synthetic_df = generate_synthetic_dataset(
        n_samples=synthetic_samples,
        output_path="data/synthetic/synthetic_scenarios.csv",
    )
    synthetic_split = chronological_split(synthetic_df, source_label="SYNTHETIC")

    public_split: ChronologicalSplit | None = None
    public_path = Path(public_csv)
    if public_path.exists():
        public_df = load_public_dataset(public_path)
        public_split = chronological_split(public_df, source_label="PUBLIC")

    primary_split = public_split if public_split is not None else synthetic_split
    primary_df = public_df if public_split is not None else synthetic_df
    data_audit = audit_dataset(primary_df, source_label=primary_split.source_label)
    print(f"[ML Pipeline] Training primary models on {primary_split.source_label} dataset "
          f"(train={len(primary_split.train)}, val={len(primary_split.val)}, test={len(primary_split.test)})")

    # 2. Fit feature stats strictly on chronological training split
    stats = fit_feature_stats(primary_split.train)
    X_train = transform_features(primary_split.train, stats)
    y_train = primary_split.train["Class"]
    X_val = transform_features(primary_split.val, stats)
    y_val = primary_split.val["Class"]

    # 3. Train Baseline Logistic Regression, Supervised Ensemble & Anomaly Detector
    baseline_lr = train_baseline_logistic(X_train, y_train)
    supervised_model = train_supervised_ensemble(X_train, y_train)
    anomaly_bundle = train_anomaly_detector(X_train, y_train, X_val)

    # 4. Validation-based 3-Engine Fusion Weight Calibration
    s_val = supervised_model.predict_proba(X_val)[:, 1]
    a_val = anomaly_bundle.score_samples(X_val)
    e_val = compute_offline_rule_scores(primary_split.val)
    fusion_cfg = calibrate_fusion_weights(
        s_val=s_val,
        a_val=a_val,
        e_val=e_val,
        y_val=y_val.to_numpy(),
        source_label=primary_split.source_label,
    )

    # 5. Separate Evaluation (never mix public and synthetic metrics)
    evaluation_reports: dict[str, Any] = {}
    splits_to_eval = [("synthetic_scenario_metrics", synthetic_split)]
    if public_split is not None:
        splits_to_eval.insert(0, ("public_baseline_metrics", public_split))

    for report_key, split in splits_to_eval:
        X_test = transform_features(split.test, stats)
        y_test = split.test["Class"].to_numpy()
        lr_test = baseline_lr.predict_proba(X_test)[:, 1]
        s_test = supervised_model.predict_proba(X_test)[:, 1]
        a_test = anomaly_bundle.score_samples(X_test)
        e_test = compute_offline_rule_scores(split.test)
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
        evaluation_reports[report_key] = {
            "logistic_baseline": evaluate_predictions(
                y_test,
                lr_test,
                review_threshold=fusion_cfg.review_threshold,
                block_threshold=fusion_cfg.block_threshold,
                source_label=split.source_label,
            ),
            "supervised_only": evaluate_predictions(
                y_test,
                s_test,
                review_threshold=fusion_cfg.review_threshold,
                block_threshold=fusion_cfg.block_threshold,
                source_label=split.source_label,
            ),
            "anomaly_only": evaluate_predictions(
                y_test,
                a_test,
                review_threshold=fusion_cfg.review_threshold,
                block_threshold=fusion_cfg.block_threshold,
                source_label=split.source_label,
            ),
            "hybrid_ml_fusion": evaluate_predictions(
                y_test,
                fused_test,
                review_threshold=fusion_cfg.review_threshold,
                block_threshold=fusion_cfg.block_threshold,
                source_label=split.source_label,
            ),
            "temporal_drift_windows": evaluate_temporal_drift(
                split.test["Time"].to_numpy(),
                y_test,
                fused_test,
                n_windows=3,
                review_threshold=fusion_cfg.review_threshold,
                block_threshold=fusion_cfg.block_threshold,
                source_label=split.source_label,
            ),
        }
        if "fraud_pattern" in split.test.columns:
            patterns = split.test["fraud_pattern"].to_numpy()
            known_mask = (patterns == "LEGIT") | (patterns == "KNOWN")
            zeroday_mask = (patterns == "LEGIT") | (patterns == "ZERODAY")
            if int(y_test[known_mask].sum()) > 0:
                evaluation_reports[report_key]["synthetic_known_pattern"] = evaluate_predictions(
                    y_test[known_mask],
                    fused_test[known_mask],
                    review_threshold=fusion_cfg.review_threshold,
                    block_threshold=fusion_cfg.block_threshold,
                    source_label=split.source_label,
                )
            if int(y_test[zeroday_mask].sum()) > 0:
                evaluation_reports[report_key]["synthetic_zeroday_only"] = evaluate_predictions(
                    y_test[zeroday_mask],
                    fused_test[zeroday_mask],
                    review_threshold=fusion_cfg.review_threshold,
                    block_threshold=fusion_cfg.block_threshold,
                    source_label=split.source_label,
                )

    # 6. Persist versioned artifacts + SHA-256 checksums
    sup_path = out_dir / "supervised_ensemble.joblib"
    anom_path = out_dir / "anomaly_detector.joblib"
    stats_path = out_dir / "feature_stats.json"
    fusion_path = out_dir / "fusion_config.json"
    order_path = out_dir / "feature_order.json"

    joblib.dump(supervised_model, sup_path)
    joblib.dump(anomaly_bundle, anom_path)
    stats_path.write_text(json.dumps(stats.to_dict(), indent=2), encoding="utf-8")
    fusion_path.write_text(json.dumps(fusion_cfg.to_dict(), indent=2), encoding="utf-8")
    order_path.write_text(json.dumps(FEATURE_ORDER, indent=2), encoding="utf-8")

    checksums = {
        p.name: _sha256_file(p)
        for p in (sup_path, anom_path, stats_path, fusion_path, order_path)
    }

    model_card = {
        "model_version": version,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "trained_on": primary_split.source_label,
        "data_audit": data_audit,
        "schema_hash": compute_schema_hash(),
        "feature_count": len(FEATURE_ORDER),
        "fusion_config": fusion_cfg.to_dict(),
        "checksums_sha256": checksums,
        "evaluations": evaluation_reports,
    }
    card_path = out_dir / "model_card.json"
    card_path.write_text(json.dumps(model_card, indent=2), encoding="utf-8")

    print(f"[ML Pipeline] Saved artifacts to {out_dir}")
    return model_card


def main() -> None:
    parser = argparse.ArgumentParser(description="FraudShield AI Phase 1 ML Pipeline")
    parser.add_argument("--version", default="v1.0.0", help="Artifact version tag")
    parser.add_argument("--public-csv", default="data/raw/creditcard.csv", help="Path to public CSV")
    parser.add_argument("--artifacts-root", default="artifacts", help="Output artifacts directory")
    parser.add_argument("--synthetic-samples", type=int, default=20_000, help="Synthetic rows")
    args = parser.parse_args()

    card = run_pipeline(
        version=args.version,
        public_csv=args.public_csv,
        artifacts_root=args.artifacts_root,
        synthetic_samples=args.synthetic_samples,
    )
    print(json.dumps(card["evaluations"], indent=2))


if __name__ == "__main__":
    main()
