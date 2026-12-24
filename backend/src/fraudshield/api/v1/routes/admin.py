"""Admin-only operational routes (DLQ inspection & controlled replay)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, enforce_admin_rate_limit, require_admin

router = APIRouter(prefix="/admin", tags=["Admin Operations"])


@router.get("/dlq")
def get_dlq_status(
    _principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return container.dlq_service.status()


@router.post("/dlq/replay", dependencies=[Depends(enforce_admin_rate_limit)])
def replay_dlq(
    limit: int = Query(default=50, ge=1, le=500),
    discard_invalid: bool = Query(default=True),
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    return container.dlq_service.replay(
        actor=principal.actor_id,
        limit=limit,
        discard_invalid=discard_invalid,
    )
