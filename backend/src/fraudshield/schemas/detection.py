"""Hybrid fraud detection response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class TriggeredRuleDetail(BaseModel):
    rule_id: str
    name: str
    action: Literal["SCORE_BOOST", "FORCE_REVIEW", "FORCE_BLOCK", "FORCE_APPROVE"]
    risk_contribution: float = Field(ge=0.0, le=1.0)
    reason: str


class PillarBreakdown(BaseModel):
    supervised_score: float = Field(ge=0.0, le=1.0)
    anomaly_score: float = Field(ge=0.0, le=1.0)
    rule_score: float = Field(ge=0.0, le=1.0)
    weights: dict[str, float]
    triggered_rules: list[TriggeredRuleDetail] = []
    override_applied: str | None = None
    velocity_available: bool = True
    graph_score: float = Field(default=0.0, ge=0.0, le=1.0)
    graph_ring_detected: bool = False


class HybridDetectionResponse(BaseModel):
    transaction_id: str
    idempotency_key: str | None = None
    idempotent_replay: bool = False
    decision: Literal["APPROVE", "REVIEW", "CHALLENGE", "BLOCK"]
    final_risk_score: float = Field(ge=0.0, le=1.0)
    amount_usd: float
    currency: str
    account_id: str
    pillars: PillarBreakdown
    model_version: str
    latency_ms: float
    timestamp: datetime
    degraded: bool = False
    degraded_reasons: list[str] = []
    step_up_required: bool = False
    challenge_id: str | None = None


class BatchDetectionResponse(BaseModel):
    results: list[HybridDetectionResponse]
    total_processed: int
    total_latency_ms: float


class TransactionSummary(BaseModel):
    transaction_id: str
    timestamp: datetime
    account_id: str
    amount_usd: float
    currency: str
    decision: Literal["APPROVE", "REVIEW", "CHALLENGE", "BLOCK"]
    final_risk_score: float
    supervised_score: float
    anomaly_score: float
    rule_score: float
    model_version: str
