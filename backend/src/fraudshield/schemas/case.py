"""Pydantic schemas for Component 5: Fraud Investigation Centre."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

CasePriority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
CaseStatus = Literal["OPEN", "IN_REVIEW", "ESCALATED", "CLOSED"]
CaseDisposition = Literal["CONFIRMED_FRAUD", "FALSE_POSITIVE", "INCONCLUSIVE"]


class CaseCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    account_id: str = Field(min_length=1, max_length=128)
    priority: CasePriority = "MEDIUM"
    summary: str = Field(default="", max_length=2000)
    alert_ids: list[str] = Field(default_factory=list)
    transaction_ids: list[str] = Field(default_factory=list)


class CaseLinkRequest(BaseModel):
    alert_id: str | None = Field(default=None, max_length=64)
    transaction_id: str | None = Field(default=None, max_length=64)


class CaseAssignRequest(BaseModel):
    assigned_to: str = Field(min_length=1, max_length=128)


class CaseStatusUpdate(BaseModel):
    status: Literal["IN_REVIEW", "ESCALATED"]


class CaseCloseRequest(BaseModel):
    disposition: CaseDisposition
    summary: str | None = Field(default=None, max_length=2000)


class CaseNoteCreate(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class CaseLinkResponse(BaseModel):
    id: int
    alert_id: str | None
    transaction_id: str | None
    added_by: str
    added_at: datetime


class CaseNoteResponse(BaseModel):
    note_id: str
    author: str
    body: str
    created_at: datetime


class CaseAuditResponse(BaseModel):
    audit_id: str
    actor: str
    action: str
    details: dict[str, Any]
    created_at: datetime


class CaseSummary(BaseModel):
    case_id: str
    title: str
    account_id: str
    priority: CasePriority
    status: CaseStatus
    assigned_to: str | None
    disposition: CaseDisposition | None
    summary: str
    created_by: str
    created_at: datetime
    updated_at: datetime
    closed_by: str | None
    closed_at: datetime | None


class CaseDetailResponse(CaseSummary):
    links: list[CaseLinkResponse]
    notes: list[CaseNoteResponse]
    audit_log: list[CaseAuditResponse]


class CaseMetricsResponse(BaseModel):
    total: int
    by_status: dict[str, int]
    by_disposition: dict[str, int]
