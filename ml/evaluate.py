"""Enterprise fraud model evaluation: PR-AUC, FPR, Capacity@K, and calibration quality."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)


def compute_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    """Compute Expected Calibration Error (ECE) across uniform probability bins."""
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    if n == 0:
        return 0.0
    for i in range(n_bins):
        mask = (y_prob >= bins[i]) & (y_prob < bins[i + 1] if i < n_bins - 1 else y_prob <= bins[i + 1])
        count = int(mask.sum())
        if count > 0:
            avg_conf = float(y_prob[mask].mean())
            avg_acc = float(y_true[mask].mean())
            ece += (count / n) * abs(avg_acc - avg_conf)
    return float(ece)


def recall_at_capacity(y_true: np.ndarray, y_score: np.ndarray, capacity_frac: float) -> float:
    """Fraud detection rate (recall) when reviewing only the top `capacity_frac` highest-risk txns."""
    if not (0.0 < capacity_frac <= 1.0):
        raise ValueError("capacity_frac must be in (0.0, 1.0].")
    y_true_arr = np.asarray(y_true, dtype=int)
    y_score_arr = np.asarray(y_score, dtype=float)
    if len(y_true_arr) != len(y_score_arr):
        raise ValueError("y_true and y_score must have the same length.")
    total_pos = int(y_true_arr.sum())
    if total_pos == 0 or len(y_true_arr) == 0:
        return 0.0
    k = max(1, int(len(y_true_arr) * capacity_frac))
    top_k_idx = np.argsort(-y_score_arr, kind="mergesort")[:k]
    return float(y_true_arr[top_k_idx].sum() / total_pos)


def evaluate_predictions(
    y_true: np.ndarray,
    y_score: np.ndarray,
    review_threshold: float = 0.30,
    block_threshold: float = 0.70,
    source_label: str = "SYNTHETIC",
    amounts: np.ndarray | None = None,
) -> dict[str, Any]:
    """Compute comprehensive fraud evaluation metrics at operating thresholds."""
    raw_true = np.asarray(y_true)
    y_score_arr = np.asarray(y_score, dtype=float)

    if len(raw_true) == 0 or len(y_score_arr) == 0:
        raise ValueError("y_true and y_score must be non-empty.")
    if len(raw_true) != len(y_score_arr):
        raise ValueError("y_true and y_score must have the same length.")
    if not np.all(np.isin(raw_true, [0, 1])):
        raise ValueError("y_true must contain only binary values 0 and 1.")
    if not np.isfinite(y_score_arr).all():
        raise ValueError("y_score must contain only finite values.")
    if not (0.0 <= review_threshold <= block_threshold <= 1.0):
        raise ValueError("Thresholds must satisfy 0.0 <= review_threshold <= block_threshold <= 1.0.")

    y_true_arr = raw_true.astype(int)

    has_both_classes = len(np.unique(y_true_arr)) == 2
    roc_auc = float(roc_auc_score(y_true_arr, y_score_arr)) if has_both_classes else 0.0
    pr_auc = float(average_precision_score(y_true_arr, y_score_arr)) if has_both_classes else 0.0
    brier = float(brier_score_loss(y_true_arr, y_score_arr))
    ece = compute_ece(y_true_arr, y_score_arr)

    def _threshold_stats(thresh: float) -> dict[str, float]:
        preds = (y_score_arr >= thresh).astype(int)
        tn, fp, fn, tp = confusion_matrix(y_true_arr, preds, labels=[0, 1]).ravel()
        fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
        return {
            "threshold": thresh,
            "precision": float(precision_score(y_true_arr, preds, zero_division=0)),
            "recall": float(recall_score(y_true_arr, preds, zero_division=0)),
            "f1": float(f1_score(y_true_arr, preds, zero_division=0)),
            "fpr": fpr,
            "tp": int(tp),
            "fp": int(fp),
            "fn": int(fn),
            "tn": int(tn),
        }

    report: dict[str, Any] = {
        "data_source": source_label,
        "n_samples": int(len(y_true_arr)),
        "n_fraud": int(y_true_arr.sum()),
        "fraud_rate": float(y_true_arr.mean()) if len(y_true_arr) else 0.0,
        "roc_auc": round(roc_auc, 5),
        "pr_auc": round(pr_auc, 5),
        "brier_score": round(brier, 5),
        "ece": round(ece, 5),
        "recall_at_top_1pct_capacity": round(recall_at_capacity(y_true_arr, y_score_arr, 0.01), 5),
        "recall_at_top_5pct_capacity": round(recall_at_capacity(y_true_arr, y_score_arr, 0.05), 5),
        "at_review_threshold": _threshold_stats(review_threshold),
        "at_block_threshold": _threshold_stats(block_threshold),
    }
    if amounts is not None:
        amt_arr = np.asarray(amounts, dtype=float)
        if len(amt_arr) != len(y_true_arr):
            raise ValueError("amounts and y_true must have the same length.")
        total_fraud_amt = float(amt_arr[y_true_arr == 1].sum())
        blocked_mask = y_score_arr >= block_threshold
        prevented_amt = float(amt_arr[(y_true_arr == 1) & blocked_mask].sum())
        false_decline_amt = float(amt_arr[(y_true_arr == 0) & blocked_mask].sum())
        total_blocked_amt = prevented_amt + false_decline_amt
        report["dollar_weighted_recall_at_block"] = round(
            (prevented_amt / total_fraud_amt) if total_fraud_amt > 0 else 0.0, 5
        )
        report["dollar_weighted_precision_at_block"] = round(
            (prevented_amt / total_blocked_amt) if total_blocked_amt > 0 else 0.0, 5
        )
    return report


def evaluate_temporal_drift(
    time_values: np.ndarray,
    y_true: np.ndarray,
    y_score: np.ndarray,
    n_windows: int = 3,
    review_threshold: float = 0.30,
    block_threshold: float = 0.70,
    source_label: str = "SYNTHETIC",
) -> list[dict[str, Any]]:
    """Evaluate model stability across sequential chronological windows of the test set."""
    if n_windows < 1:
        raise ValueError("n_windows must be >= 1.")
    t_arr = np.asarray(time_values, dtype=float)
    y_true_arr = np.asarray(y_true, dtype=int)
    y_score_arr = np.asarray(y_score, dtype=float)
    if not (len(t_arr) == len(y_true_arr) == len(y_score_arr)):
        raise ValueError("time_values, y_true, and y_score must have the same length.")

    n = len(y_true_arr)
    edges = np.linspace(0, n, n_windows + 1, dtype=int)
    windows: list[dict[str, Any]] = []
    for idx in range(n_windows):
        start, end = int(edges[idx]), int(edges[idx + 1])
        if end <= start:
            continue
        report = evaluate_predictions(
            y_true_arr[start:end],
            y_score_arr[start:end],
            review_threshold=review_threshold,
            block_threshold=block_threshold,
            source_label=source_label,
        )
        windows.append(
            {
                "window_index": idx + 1,
                "time_start": round(float(t_arr[start]), 2),
                "time_end": round(float(t_arr[end - 1]), 2),
                "n_samples": report["n_samples"],
                "n_fraud": report["n_fraud"],
                "roc_auc": report["roc_auc"],
                "pr_auc": report["pr_auc"],
                "recall_at_top_1pct_capacity": report["recall_at_top_1pct_capacity"],
                "block_fpr": report["at_block_threshold"]["fpr"],
            }
        )
    return windows
