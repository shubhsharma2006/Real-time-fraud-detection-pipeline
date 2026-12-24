"""Supervised ML detection service with SHA-256 artifact integrity verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from fraudshield.core.exceptions import ArtifactIntegrityError, ModelNotFoundError


def verify_checksum(file_path: Path, expected_sha256: str | None) -> None:
    """Verify SHA-256 digest of an artifact before loading."""
    if not expected_sha256:
        return
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    actual = h.hexdigest()
    if actual != expected_sha256:
        raise ArtifactIntegrityError(
            f"SHA-256 mismatch for {file_path.name}: expected {expected_sha256}, got {actual}"
        )


class SupervisedMLService:
    """Engine A: Calibrated RandomForest + HistGradientBoosting ensemble inference."""

    def __init__(
        self,
        artifacts_dir: Path,
        model_version: str,
        verify_integrity: bool = True,
    ) -> None:
        self.model: Any = None
        self.model_version = model_version
        self.model_card: dict[str, Any] = {}
        self.load_version(artifacts_dir, model_version, verify_integrity)

    def load_version(
        self,
        artifacts_dir: Path,
        model_version: str,
        verify_integrity: bool = True,
    ) -> None:
        version_dir = artifacts_dir / model_version
        model_path = version_dir / "supervised_ensemble.joblib"
        card_path = version_dir / "model_card.json"

        if not model_path.exists() or not card_path.exists():
            raise ModelNotFoundError(f"Supervised model artifacts missing for version '{model_version}'.")

        card = json.loads(card_path.read_text(encoding="utf-8"))
        if verify_integrity:
            expected = card.get("checksums_sha256", {}).get("supervised_ensemble.joblib")
            verify_checksum(model_path, expected)

        self.model = joblib.load(model_path)
        # Disable multi-process pool overhead for low-latency single-row inference
        for cal in getattr(self.model, "calibrated_classifiers_", []):
            est = getattr(cal, "estimator", None)
            for sub in getattr(est, "named_estimators_", {}).values():
                if hasattr(sub, "n_jobs"):
                    sub.n_jobs = 1
        self.model_card = card
        self.model_version = model_version

    def predict_score(self, features: pd.DataFrame) -> float:
        prob = float(self.model.predict_proba(features)[0][1])
        return float(np.clip(prob, 0.0, 1.0))

    def predict_batch_scores(self, features: pd.DataFrame) -> list[float]:
        probs = self.model.predict_proba(features)[:, 1]
        return [float(np.clip(p, 0.0, 1.0)) for p in probs]
