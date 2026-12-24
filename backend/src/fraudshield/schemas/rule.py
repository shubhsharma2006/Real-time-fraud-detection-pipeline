"""Enterprise rule engine & audit log schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RuleAction = Literal["SCORE_BOOST", "FORCE_REVIEW", "FORCE_BLOCK", "FORCE_APPROVE"]
RuleConditionType = Literal[
    "AMOUNT_USD_GT",
    "ODD_HOUR_AND_AMOUNT_GT",
    "VELOCITY_COUNT_GT",
    "BLOCKLIST_ENTITY",
]


class RuleCreate(BaseModel):
    rule_id: str = Field(min_length=2, max_length=64, pattern=r"^[A-Z0-9_]+$")
    name: str = Field(min_length=2, max_length=128)
    description: str = Field(default="", max_length=512)
    condition_type: RuleConditionType
    threshold: float = Field(ge=0.0)
    extra_param: float | None = None  # e.g., hour cutoff or window seconds
    risk_weight: float = Field(default=0.35, ge=0.0, le=1.0)
    action: RuleAction = "SCORE_BOOST"
    allow_override: bool = False
    priority: int = Field(default=100, ge=1, le=1000)
    enabled: bool = True


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=128)
    description: str | None = Field(default=None, max_length=512)
    threshold: float | None = Field(default=None, ge=0.0)
    extra_param: float | None = None
    risk_weight: float | None = Field(default=None, ge=0.0, le=1.0)
    action: RuleAction | None = None
    allow_override: bool | None = None
    priority: int | None = Field(default=None, ge=1, le=1000)
    enabled: bool | None = None


class RuleResponse(BaseModel):
    rule_id: str
    name: str
    description: str
    condition_type: RuleConditionType
    threshold: float
    extra_param: float | None = None
    risk_weight: float
    action: RuleAction
    allow_override: bool
    priority: int
    enabled: bool
    updated_at: datetime


class RuleAuditResponse(BaseModel):
    audit_id: str
    rule_id: str
    actor: str
    operation: str
    before_state: dict[str, Any] | None = None
    after_state: dict[str, Any] | None = None
    timestamp: datetime


class BlocklistCreate(BaseModel):
    entity_type: Literal["account_id", "device_id", "ip_address", "merchant_id"]
    entity_value: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=2, max_length=256)


class BlocklistResponse(BaseModel):
    entity_type: str
    entity_value: str
    reason: str
    created_by: str
    created_at: datetime
