"""Online feature engineering service sharing the exact contract of ml/features.py."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from fraudshield.core.exceptions import ModelNotFoundError
from fraudshield.schemas.transaction import TransactionRequest
from ml.features import FeatureStats, normalize_amount_to_usd, transform_features


class FeatureEngineeringService:
    """Builds model-ready feature vectors with zero training-serving skew."""

    def __init__(self, artifacts_dir: Path, model_version: str) -> None:
        self.stats: FeatureStats | None = None
        self.model_version = model_version
        self.load_version(artifacts_dir, model_version)

    def load_version(self, artifacts_dir: Path, model_version: str) -> None:
        stats_path = artifacts_dir / model_version / "feature_stats.json"
        if not stats_path.exists():
            raise ModelNotFoundError(f"Feature stats not found at {stats_path}")
        data = json.loads(stats_path.read_text(encoding="utf-8"))
        self.stats = FeatureStats.from_dict(data)
        self.model_version = model_version

    def compute_amount_usd(self, txn: TransactionRequest) -> float:
        return float(normalize_amount_to_usd(txn.Amount, txn.currency))

    def build_features(self, txn: TransactionRequest) -> pd.DataFrame:
        if self.stats is None:
            raise ModelNotFoundError("FeatureStats not loaded.")
        row = txn.model_dump()
        df = pd.DataFrame([row])
        return transform_features(df, self.stats)

    def build_batch_features(self, txns: list[TransactionRequest]) -> pd.DataFrame:
        if self.stats is None:
            raise ModelNotFoundError("FeatureStats not loaded.")
        df = pd.DataFrame([t.model_dump() for t in txns])
        return transform_features(df, self.stats)
