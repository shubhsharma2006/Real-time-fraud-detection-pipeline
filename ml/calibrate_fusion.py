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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def calibrate_fusion_weights(
    s_val: np.ndarray,
    a_val: np.ndarray,
    y_val: np.ndarray,
    e_val: np.ndarray | None = None,
    fn_cost: float = 20.0,
    fp_cost: float = 1.0,
    source_label: str = "SYNTHETIC",
) -> FusionConfig:
    """Tune (w_supervised, w_anomaly) and block_threshold on chronological validation data.

    Reserves w_rule=0.20 (or scales w_s + w_a = 0.80) so live deterministic rules
    retain their configured influence when deployed online.
    """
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

    for ws in (0.45, 0.50, 0.55, 0.60, 0.65, 0.70):
        wa = round(0.80 - ws, 2)
        fused = np.clip(ws * s_val + wa * a_val + w_rule * e_val, 0.0, 1.0)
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

    review_t = round(max(0.20, min(0.35, best_block_t * 0.45)), 2)
    return FusionConfig(
        w_supervised=best_ws,
        w_anomaly=best_wa,
        w_rule=w_rule,
        review_threshold=review_t,
        block_threshold=best_block_t,
        calibration_source=source_label,
    )
