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
    total_pos = int(y_true.sum())
    if total_pos == 0 or len(y_true) == 0:
        return 0.0
    k = max(1, int(len(y_true) * capacity_frac))
    top_k_idx = np.argsort(y_score)[::-1][:k]
    return float(y_true[top_k_idx].sum() / total_pos)


def evaluate_predictions(
    y_true: np.ndarray,
    y_score: np.ndarray,
    review_threshold: float = 0.30,
    block_threshold: float = 0.70,
    source_label: str = "SYNTHETIC",
) -> dict[str, Any]:
    """Compute comprehensive fraud evaluation metrics at operating thresholds."""
    y_true_arr = np.asarray(y_true, dtype=int)
    y_score_arr = np.asarray(y_score, dtype=float)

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

    return {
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
