"""MLOps drift monitoring (PSI) and champion-vs-challenger promotion gate."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd


def compute_psi(expected_props: np.ndarray, actual_props: np.ndarray, eps: float = 1e-6) -> float:
    """Compute Population Stability Index (PSI) between expected and actual bin proportions."""
    e = np.clip(np.asarray(expected_props, dtype=float), eps, 1.0)
    a = np.clip(np.asarray(actual_props, dtype=float), eps, 1.0)
    e = e / e.sum()
    a = a / a.sum()
    return float(np.sum((a - e) * np.log(a / e)))


def compute_feature_drift(
    baseline_histograms: dict[str, dict[str, list[float]]],
    current_df: pd.DataFrame,
) -> dict[str, Any]:
    """Compute per-feature PSI drift against training baseline quantile histograms."""
    features_report: dict[str, dict[str, Any]] = {}
    max_psi = 0.0
    for col, hist in baseline_histograms.items():
        if col not in current_df.columns or len(current_df) == 0:
            continue
        edges = np.asarray(hist["edges"], dtype=float)
        expected = np.asarray(hist["proportions"], dtype=float)
        vals = np.clip(current_df[col].to_numpy(dtype=float), edges[0], edges[-1])
        counts, _ = np.histogram(vals, bins=edges)
        actual = (counts + 1e-6) / (counts.sum() + 1e-6 * len(counts))
        psi = round(compute_psi(expected, actual), 5)
        max_psi = max(max_psi, psi)
        status = "CRITICAL" if psi >= 0.25 else "WARNING" if psi >= 0.10 else "STABLE"
        features_report[col] = {"psi": psi, "status": status}

    overall = "CRITICAL" if max_psi >= 0.25 else "WARNING" if max_psi >= 0.10 else "STABLE"
    return {
        "overall_status": overall,
        "max_psi": round(max_psi, 5),
        "n_samples": int(len(current_df)),
        "features": features_report,
    }


def evaluate_challenger_promotion(
    champion_metrics: dict[str, Any],
    challenger_metrics: dict[str, Any],
    min_pr_auc_delta: float = 0.0,
    max_fpr_increase: float = 0.01,
) -> dict[str, Any]:
    """Compare challenger vs. champion model metrics on held-out future data."""
    champ_pr = float(champion_metrics.get("pr_auc", 0.0))
    chall_pr = float(challenger_metrics.get("pr_auc", 0.0))
    champ_roc = float(champion_metrics.get("roc_auc", 0.0))
    chall_roc = float(challenger_metrics.get("roc_auc", 0.0))
    champ_fpr = float(champion_metrics.get("at_block_threshold", {}).get("fpr", 0.0))
    chall_fpr = float(challenger_metrics.get("at_block_threshold", {}).get("fpr", 0.0))

    pr_delta = chall_pr - champ_pr
    fpr_delta = chall_fpr - champ_fpr
    reasons: list[str] = []

    if pr_delta < min_pr_auc_delta:
        reasons.append(f"PR-AUC delta ({pr_delta:+.5f}) below required threshold ({min_pr_auc_delta:+.5f})")
    if fpr_delta > max_fpr_increase:
        reasons.append(f"Block FPR increased by {fpr_delta:+.5f} (max allowed {max_fpr_increase:+.5f})")

    promote = len(reasons) == 0
    if promote:
        reasons.append(f"Challenger passed PR-AUC ({chall_pr:.5f} vs {champ_pr:.5f}) and FPR guardrail.")

    return {
        "promote": promote,
        "pr_auc_delta": round(pr_delta, 5),
        "roc_auc_delta": round(chall_roc - champ_roc, 5),
        "block_fpr_delta": round(fpr_delta, 5),
        "reasons": reasons,
    }
