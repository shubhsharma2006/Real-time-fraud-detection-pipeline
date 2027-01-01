"""Automated Component 5 -> Component 6 closed-loop retraining pipeline.

Extracts closed investigation cases (`CONFIRMED_FRAUD` -> 1, `FALSE_POSITIVE` -> 0)
joined with stored transaction feature payloads (respecting chargeback maturity delay
for un-reviewed negative samples), trains a challenger model chronologically, and runs
the champion-vs-challenger promotion gate.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.case import CaseAlertLinkRecord, InvestigationCaseRecord
from fraudshield.models.transaction import TransactionRecord
from ml.calibrate_fusion import calibrate_fusion_weights, compute_hybrid_scores
from ml.evaluate import evaluate_predictions
from ml.monitor_drift import evaluate_challenger_promotion
from ml.raw_features import RAW_FEATURE_ORDER, compute_raw_schema_hash
from ml.train_anomaly import train_anomaly_detector
from ml.train_raw_pipeline import _build_baseline_histograms, _sha256_file
from ml.train_supervised import train_supervised_ensemble


def extract_feedback_dataset(
    session_factory: sessionmaker[Session],
    *,
    feature_columns: list[str] | None = None,
    maturity_days: int = 30,
    include_mature_negatives: bool = True,
) -> tuple[pd.DataFrame, pd.Series]:
    """Build a chronological labeled dataset from Component 5 case dispositions."""
    cols = feature_columns or RAW_FEATURE_ORDER
    cutoff = datetime.now(timezone.utc) - timedelta(days=maturity_days)

    rows: list[dict[str, Any]] = []
    labels: list[int] = []
    timestamps: list[datetime] = []
    seen_txn_ids: set[str] = set()

    with session_factory() as session:
        closed_cases = session.scalars(
            select(InvestigationCaseRecord).where(
                InvestigationCaseRecord.status == "CLOSED",
                InvestigationCaseRecord.disposition.in_(["CONFIRMED_FRAUD", "FALSE_POSITIVE"]),
            )
        ).all()

        for case in closed_cases:
            label = 1 if case.disposition == "CONFIRMED_FRAUD" else 0
            links = session.scalars(
                select(CaseAlertLinkRecord).where(
                    CaseAlertLinkRecord.case_id == case.case_id,
                    CaseAlertLinkRecord.transaction_id.is_not(None),
                )
            ).all()
            for link in links:
                if not link.transaction_id or link.transaction_id in seen_txn_ids:
                    continue
                txn = session.get(TransactionRecord, link.transaction_id)
                if txn is None or not txn.features_json:
                    continue
                feat = json.loads(txn.features_json)
                if not all(c in feat for c in cols):
                    continue
                seen_txn_ids.add(txn.transaction_id)
                rows.append({c: float(feat[c]) for c in cols})
                labels.append(label)
                timestamps.append(txn.timestamp)

        if include_mature_negatives:
            mature_approves = session.scalars(
                select(TransactionRecord).where(
                    TransactionRecord.decision == "APPROVE",
                    TransactionRecord.timestamp <= cutoff,
                )
            ).all()
            for txn in mature_approves:
                if txn.transaction_id in seen_txn_ids or not txn.features_json:
                    continue
                feat = json.loads(txn.features_json)
                if not all(c in feat for c in cols):
                    continue
                seen_txn_ids.add(txn.transaction_id)
                rows.append({c: float(feat[c]) for c in cols})
                labels.append(0)
                timestamps.append(txn.timestamp)

    if not rows:
        return pd.DataFrame(columns=cols), pd.Series(dtype=int, name="label")

    order = np.argsort([t.timestamp() for t in timestamps], kind="mergesort")
    X = pd.DataFrame([rows[i] for i in order], columns=cols).reset_index(drop=True)
    y = pd.Series([labels[i] for i in order], dtype=int, name="label").reset_index(drop=True)
    return X, y


def retrain_challenger_from_cases(
    session_factory: sessionmaker[Session],
    *,
    challenger_version: str,
    champion_version: str = "raw_payment_v1",
    artifacts_root: Path = Path("artifacts"),
    min_samples: int = 20,
) -> dict[str, Any]:
    """Train a challenger model from Component 5 feedback and evaluate against champion."""
    X, y = extract_feedback_dataset(session_factory, feature_columns=RAW_FEATURE_ORDER)
    n = len(X)
    positives = int(y.sum()) if n > 0 else 0
    negatives = n - positives

    if n < min_samples or positives < 4 or negatives < 4:
        return {
            "status": "insufficient_feedback_data",
            "samples": n,
            "confirmed_fraud": positives,
            "false_positive_or_mature_legit": negatives,
            "min_samples_required": min_samples,
            "promote": False,
        }

    train_end = max(8, int(n * 0.70))
    val_end = max(train_end + 2, int(n * 0.85))
    if val_end >= n:
        val_end = n - 2
        train_end = max(6, int(val_end * 0.80))

    X_train, y_train = X.iloc[:train_end].reset_index(drop=True), y.iloc[:train_end].reset_index(drop=True)
    X_val, y_val = X.iloc[train_end:val_end].reset_index(drop=True), y.iloc[train_end:val_end].reset_index(drop=True)
    X_test, y_test = X.iloc[val_end:].reset_index(drop=True), y.iloc[val_end:].reset_index(drop=True)

    supervised_model = train_supervised_ensemble(X_train, y_train)
    anomaly_bundle = train_anomaly_detector(X_train, y_train, X_val)

    s_val = supervised_model.predict_proba(X_val)[:, 1]
    a_val = anomaly_bundle.score_samples(X_val)
    fusion_cfg = calibrate_fusion_weights(
        s_val=s_val,
        a_val=a_val,
        e_val=np.zeros(len(X_val), dtype=float),
        y_val=y_val.to_numpy(),
        source_label="CASE_FEEDBACK",
    )

    s_test = supervised_model.predict_proba(X_test)[:, 1]
    a_test = anomaly_bundle.score_samples(X_test)
    fused_test = compute_hybrid_scores(
        s_test,
        a_test,
        np.zeros(len(X_test), dtype=float),
        w_supervised=fusion_cfg.w_supervised,
        w_anomaly=fusion_cfg.w_anomaly,
        w_rule=fusion_cfg.w_rule,
        anomaly_escalation_threshold=fusion_cfg.anomaly_escalation_threshold,
        anomaly_escalation_scale=fusion_cfg.anomaly_escalation_scale,
    )
    challenger_metrics = evaluate_predictions(
        y_test.to_numpy(),
        fused_test,
        review_threshold=fusion_cfg.review_threshold,
        block_threshold=fusion_cfg.block_threshold,
        source_label="CASE_FEEDBACK",
    )

    out_dir = artifacts_root / challenger_version
    out_dir.mkdir(parents=True, exist_ok=True)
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

    card = {
        "model_version": challenger_version,
        "feature_contract": "RAW_PAYMENT_V1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "trained_on": "CASE_FEEDBACK",
        "data_audit": {"rows": n, "fraud_count": positives, "legit_count": negatives},
        "schema_hash": compute_raw_schema_hash(),
        "feature_count": len(RAW_FEATURE_ORDER),
        "fusion_config": fusion_cfg.to_dict(),
        "checksums_sha256": checksums,
        "evaluations": {"raw_payment_metrics": {"hybrid_ml_fusion": challenger_metrics}},
    }
    (out_dir / "model_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")

    gate: dict[str, Any] = {"promote": False, "reasons": ["No champion model card found for comparison."]}
    champ_card_path = artifacts_root / champion_version / "model_card.json"
    if champ_card_path.exists():
        champ_card = json.loads(champ_card_path.read_text(encoding="utf-8"))
        champ_evals = champ_card.get("evaluations", {})
        champ_metrics = (
            champ_evals.get("raw_payment_metrics", {}).get("hybrid_ml_fusion")
            or champ_evals.get("public_baseline_metrics", {}).get("hybrid_ml_fusion")
            or {}
        )
        gate = evaluate_challenger_promotion(champ_metrics, challenger_metrics)

    return {
        "status": "trained",
        "challenger_version": challenger_version,
        "champion_version": champion_version,
        "samples": n,
        "confirmed_fraud": positives,
        "challenger_metrics": challenger_metrics,
        **gate,
    }
