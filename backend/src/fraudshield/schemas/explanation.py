"""Pydantic v2 schemas for Explainable AI (SHAP + Anomaly + Rule reasons)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from fraudshield.schemas.detection import TriggeredRuleDetail


class FeatureContribution(BaseModel):
    feature: str
    value: float
    shap_value: float
    direction: Literal["INCREASES_RISK", "DECREASES_RISK"]


class AnomalyDriver(BaseModel):
    feature: str
    value: float
    deviation_z: float


class TransactionExplanationResponse(BaseModel):
    transaction_id: str
    decision: Literal["APPROVE", "REVIEW", "BLOCK"]
    final_risk_score: float
    base_value: float
    explainer_type: Literal["tree_shap", "heuristic_fallback"]
    top_features: list[FeatureContribution]
    anomaly_drivers: list[AnomalyDriver]
    reason_codes: list[str]
    triggered_rules: list[TriggeredRuleDetail] = []
    model_version: str
    cached: bool = False
    latency_ms: float = 0.0
