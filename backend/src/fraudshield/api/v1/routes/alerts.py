"""Alerts management, atomic acknowledgement, and threshold configuration routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import (
    AuthPrincipal,
    enforce_admin_rate_limit,
    require_admin,
    require_analyst,
    require_viewer,
)
from fraudshield.repositories.alert_repo import AlertConflictError, AlertNotFoundError
from fraudshield.schemas.alert import AlertConfigResponse, AlertConfigUpdate, AlertResponse
from fraudshield.schemas.common import PaginatedResponse

router = APIRouter(prefix="/alerts", tags=["Alerts"])


@router.get("", response_model=PaginatedResponse[AlertResponse])
def list_alerts(
    severity: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    alert_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> PaginatedResponse[AlertResponse]:
    items, total = container.alert_repo.list_alerts(
        severity=severity,
        status_filter=status_filter,
        alert_type=alert_type,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse[AlertResponse](items=items, total=total, limit=limit, offset=offset)


@router.post("/{alert_id}/ack", response_model=AlertResponse)
def acknowledge_alert(
    alert_id: str,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> AlertResponse:
    try:
        return container.alert_repo.acknowledge_alert_atomic(alert_id, actor=principal.actor_id)
    except AlertNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AlertConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{alert_id}/resolve", response_model=AlertResponse)
def resolve_alert(
    alert_id: str,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> AlertResponse:
    try:
        return container.alert_repo.resolve_alert_atomic(alert_id, actor=principal.actor_id)
    except AlertNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except AlertConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/config", response_model=AlertConfigResponse)
def get_alert_config(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> AlertConfigResponse:
    return container.alert_repo.get_config()


@router.put(
    "/config",
    response_model=AlertConfigResponse,
    dependencies=[Depends(enforce_admin_rate_limit)],
)
def update_alert_config(
    payload: AlertConfigUpdate,
    _principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> AlertConfigResponse:
    return container.alert_repo.update_config(payload)
