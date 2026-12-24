"""Paginated transaction prediction history endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, require_viewer
from fraudshield.schemas.common import PaginatedResponse
from fraudshield.schemas.detection import TransactionSummary

router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.get("", response_model=PaginatedResponse[TransactionSummary])
def list_transactions(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> PaginatedResponse[TransactionSummary]:
    items, total = container.hybrid_service.list_recent_transactions(limit=limit, offset=offset)
    return PaginatedResponse[TransactionSummary](
        items=items,
        total=total,
        limit=limit,
        offset=offset,
    )
