"""Pydantic v2 schemas for Component 2 Alerts, Outbox Events, and Alert Config."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

AlertSeverity = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
AlertStatus = Literal["OPEN", "ACKNOWLEDGED", "RESOLVED"]
AlertType = Literal[
    "HIGH_RISK_TRANSACTION",
    "VELOCITY_SPIKE",
    "SUSPICIOUS_DEVICE_IP",
    "DEGRADED_FALLBACK",
]


class AlertResponse(BaseModel):
    alert_id: str
    event_id: str
    transaction_id: str
    alert_type: AlertType
    account_id: str
    device_id: str
    ip_address: str
    severity: AlertSeverity
    risk_score: float
    decision: str
    reason: str
    metadata: dict[str, Any] = {}
    occurrence_count: int = 1
    first_seen_at: datetime | None = None
    last_seen_at: datetime | None = None
    status: AlertStatus
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class AlertConfigResponse(BaseModel):
    medium_risk_threshold: float
    high_risk_threshold: float
    critical_risk_threshold: float
    velocity_alert_count: int
    shared_device_ip_threshold: int
    updated_at: datetime


class AlertConfigUpdate(BaseModel):
    medium_risk_threshold: float = Field(ge=0.0, le=1.0)
    high_risk_threshold: float = Field(ge=0.0, le=1.0)
    critical_risk_threshold: float = Field(ge=0.0, le=1.0)
    velocity_alert_count: int = Field(ge=2, le=1000)
    shared_device_ip_threshold: int = Field(ge=2, le=1000)
