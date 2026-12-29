"""Schemas for Component 4 Graph-Based Fraud Detection."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

EntityType = Literal["account", "device", "ip", "merchant", "payment_method"]


class GraphNode(BaseModel):
    id: str
    entity_type: EntityType
    entity_id: str
    tx_count: int = 0
    fraud_count: int = 0
    hop: int = 0


class GraphEdge(BaseModel):
    src: str
    dst: str
    relation_type: str
    tx_count: int
    fraud_count: int
    last_seen_at: datetime


class GraphRiskResult(BaseModel):
    graph_risk_score: float = Field(ge=0.0, le=1.0)
    ring_detected: bool = False
    connected_accounts: int = 0
    connected_fraud_count: int = 0
    reason: str | None = None


class EntityGraphResponse(BaseModel):
    root_type: EntityType
    root_id: str
    risk_score: float = Field(ge=0.0, le=1.0)
    ring_detected: bool = False
    connected_fraud_count: int = 0
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class FraudRingSummary(BaseModel):
    hub_type: EntityType
    hub_id: str
    account_count: int
    tx_count: int
    fraud_count: int
    risk_score: float = Field(ge=0.0, le=1.0)
    sample_accounts: list[str]
    last_seen_at: datetime
