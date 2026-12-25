"""Validation-based hybrid score fusion and threshold calibration."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class FusionConfig:
    """Validated weights and decision thresholds for HybridDetectionService."""

    w_supervised: float
    w_anomaly: float
    w_rule: float
    review_threshold: float
    block_threshold: float
    calibration_source: str
    anomaly_escalation_threshold: float = 0.96
    anomaly_escalation_scale: float = 0.72

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_hybrid_scores(
    s: np.ndarray | float,
    a: np.ndarray | float,
    e: np.ndarray | float,
    w_supervised: float,
    w_anomaly: float,
    w_rule: float,
    anomaly_escalation_threshold: float = 0.96,
    anomaly_escalation_scale: float = 0.72,
) -> np.ndarray:
    """Canonical 3-engine fusion shared between offline evaluation and online inference."""
    s_arr = np.asarray(s, dtype=float)
    a_arr = np.asarray(a, dtype=float)
    e_arr = np.asarray(e, dtype=float)
    linear = w_supervised * s_arr + w_anomaly * a_arr + w_rule * e_arr
    # Zero-day anomaly escalation: extreme OOD anomalies are not suppressed when S=0, E=0
    escalated = np.where(a_arr >= anomaly_escalation_threshold, a_arr * anomaly_escalation_scale, 0.0)
    return np.clip(np.maximum(linear, escalated), 0.0, 1.0)


def calibrate_fusion_weights(
    s_val: np.ndarray,
    a_val: np.ndarray,
    y_val: np.ndarray,
    e_val: np.ndarray | None = None,
    fn_cost: float = 20.0,
    fp_cost: float = 1.0,
    source_label: str = "SYNTHETIC",
) -> FusionConfig:
    """Tune (w_supervised, w_anomaly) and block_threshold on chronological validation data."""
    if e_val is None:
        e_val = np.zeros_like(s_val, dtype=float)

    y_arr = np.asarray(y_val, dtype=int)
    if len(np.unique(y_arr)) < 2:
        return FusionConfig(
            w_supervised=0.55,
            w_anomaly=0.25,
            w_rule=0.20,
            review_threshold=0.30,
            block_threshold=0.70,
            calibration_source=f"{source_label}_DEFAULT_FALLBACK",
        )

    w_rule = 0.20
    best_cost = float("inf")
    best_ws = 0.55
    best_wa = 0.25
    best_block_t = 0.70
    best_anom_t = 0.85
    best_anom_scale = 0.80

    for ws in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
        wa = round(0.80 - ws, 2)
        for anom_t in (0.80, 0.85, 0.90, 0.96):
            for anom_scale in (0.72, 0.80, 0.85):
                fused = compute_hybrid_scores(
                    s_val,
                    a_val,
                    e_val,
                    ws,
                    wa,
                    w_rule,
                    anomaly_escalation_threshold=anom_t,
                    anomaly_escalation_scale=anom_scale,
                )
                for bt in (0.55, 0.60, 0.65, 0.70, 0.75, 0.80):
                    preds = (fused >= bt).astype(int)
                    fn = int(((y_arr == 1) & (preds == 0)).sum())
                    fp = int(((y_arr == 0) & (preds == 1)).sum())
                    cost = fn_cost * fn + fp_cost * fp
                    if cost < best_cost:
                        best_cost = cost
                        best_ws = ws
                        best_wa = wa
                        best_block_t = bt
                        best_anom_t = anom_t
                        best_anom_scale = anom_scale

    review_t = round(max(0.20, min(0.35, best_block_t * 0.45)), 2)
    return FusionConfig(
        w_supervised=best_ws,
        w_anomaly=best_wa,
        w_rule=w_rule,
        review_threshold=review_t,
        block_threshold=best_block_t,
        anomaly_escalation_threshold=best_anom_t,
        anomaly_escalation_scale=best_anom_scale,
        calibration_source=source_label,
    )
