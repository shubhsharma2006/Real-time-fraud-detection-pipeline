"""Unsupervised anomaly detection training: IsolationForest on legitimate baseline."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import RobustScaler


@dataclass(frozen=True)
class AnomalyModelBundle:
    """Scaler + IsolationForest + score normalization bounds."""

    scaler: RobustScaler
    detector: IsolationForest
    score_min: float
    score_max: float

    def score_samples(self, X: pd.DataFrame) -> np.ndarray:
        """Return normalized anomaly risk scores in [0.0, 1.0] (higher = more anomalous)."""
        X_scaled = self.scaler.transform(X)
        # IsolationForest decision_function: higher = more normal, lower/negative = more anomalous
        raw_normality = self.detector.decision_function(X_scaled)
        # Invert so higher = more anomalous
        raw_anomaly = -raw_normality
        denom = max(self.score_max - self.score_min, 1e-6)
        normalized = (raw_anomaly - self.score_min) / denom
        return np.clip(normalized, 0.0, 1.0)


def train_anomaly_detector(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    contamination: float = 0.02,
    random_state: int = 42,
) -> AnomalyModelBundle:
    """Fit RobustScaler + IsolationForest strictly on legitimate (Class == 0) training rows."""
    X_legit = X_train.loc[y_train == 0]
    if len(X_legit) == 0:
        raise ValueError("No legitimate (Class == 0) rows available to train anomaly detector.")

    scaler = RobustScaler()
    X_legit_scaled = scaler.fit_transform(X_legit)

    detector = IsolationForest(
        n_estimators=150,
        contamination=contamination,
        random_state=random_state,
        n_jobs=-1,
    )
    detector.fit(X_legit_scaled)

    # Calibrate [0, 1] normalization bounds on chronological validation set
    X_val_scaled = scaler.transform(X_val)
    val_anomaly = -detector.decision_function(X_val_scaled)
    score_min = float(np.percentile(val_anomaly, 1))
    score_max = float(np.percentile(val_anomaly, 99.5))

    return AnomalyModelBundle(
        scaler=scaler,
        detector=detector,
        score_min=score_min,
        score_max=score_max,
    )
