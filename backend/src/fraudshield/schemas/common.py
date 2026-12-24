"""Common response envelopes, pagination, and health schemas."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class HealthStatus(BaseModel):
    status: str
    service: str
    version: str
    checks: dict[str, str] = {}


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    request_id: str


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int
