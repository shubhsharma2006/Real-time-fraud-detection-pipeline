"""Unsupervised anomaly detection service (IsolationForest)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from fraudshield.core.exceptions import ModelNotFoundError
from fraudshield.services.supervised_service import verify_checksum


class AnomalyDetectionService:
    """Engine B: IsolationForest inference returning normalized suspiciousness [0, 1]."""

    def __init__(
        self,
        artifacts_dir: Path,
        model_version: str,
        verify_integrity: bool = True,
    ) -> None:
        self.bundle: Any = None
        self.model_version = model_version
        self.load_version(artifacts_dir, model_version, verify_integrity)

    def load_version(
        self,
        artifacts_dir: Path,
        model_version: str,
        verify_integrity: bool = True,
    ) -> None:
        version_dir = artifacts_dir / model_version
        anom_path = version_dir / "anomaly_detector.joblib"
        card_path = version_dir / "model_card.json"

        if not anom_path.exists() or not card_path.exists():
            raise ModelNotFoundError(f"Anomaly detector artifacts missing for version '{model_version}'.")

        card = json.loads(card_path.read_text(encoding="utf-8"))
        if verify_integrity:
            expected = card.get("checksums_sha256", {}).get("anomaly_detector.joblib")
            verify_checksum(anom_path, expected)

        self.bundle = joblib.load(anom_path)
        if hasattr(getattr(self.bundle, "detector", None), "n_jobs"):
            self.bundle.detector.n_jobs = 1
        self.model_version = model_version

    def predict_score(self, features: pd.DataFrame) -> float:
        return float(self.bundle.score_samples(features)[0])

    def predict_batch_scores(self, features: pd.DataFrame) -> list[float]:
        scores = self.bundle.score_samples(features)
        return [float(s) for s in scores]
