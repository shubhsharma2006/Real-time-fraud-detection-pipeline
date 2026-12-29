"""Component 5 Investigation Centre API routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, require_analyst, require_viewer
from fraudshield.repositories.case_repo import CaseClosedError, CaseNotFoundError
from fraudshield.schemas.case import (
    CaseAssignRequest,
    CaseCloseRequest,
    CaseCreate,
    CaseDetailResponse,
    CaseLinkRequest,
    CaseMetricsResponse,
    CaseNoteCreate,
    CaseStatusUpdate,
    CaseSummary,
)
from fraudshield.schemas.common import PaginatedResponse

router = APIRouter(prefix="/cases", tags=["Investigation Centre"])


@router.get("", response_model=PaginatedResponse[CaseSummary])
def list_cases(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    assigned_to: str | None = Query(default=None),
    disposition: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> PaginatedResponse[CaseSummary]:
    items, total = container.case_repo.list_cases(
        status_filter=status_filter,
        priority=priority,
        assigned_to=assigned_to,
        disposition=disposition,
        limit=limit,
        offset=offset,
    )
    return PaginatedResponse[CaseSummary](items=items, total=total, limit=limit, offset=offset)


@router.get("/summary", response_model=CaseMetricsResponse)
def get_case_summary(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> CaseMetricsResponse:
    return container.case_repo.get_metrics()


@router.get("/{case_id}", response_model=CaseDetailResponse)
def get_case_detail(
    case_id: str,
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    try:
        return container.case_repo.get_case_detail(case_id)
    except CaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("", response_model=CaseDetailResponse, status_code=status.HTTP_201_CREATED)
def create_case(
    payload: CaseCreate,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    return container.case_repo.create_case(payload, actor=principal.actor_id)


@router.post("/{case_id}/links", response_model=CaseDetailResponse)
def link_case_entity(
    case_id: str,
    payload: CaseLinkRequest,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    try:
        return container.case_repo.link_entity(
            case_id,
            alert_id=payload.alert_id,
            transaction_id=payload.transaction_id,
            actor=principal.actor_id,
        )
    except CaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CaseClosedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{case_id}/assign", response_model=CaseDetailResponse)
def assign_case(
    case_id: str,
    payload: CaseAssignRequest,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    try:
        return container.case_repo.assign_case(case_id, payload.assigned_to, actor=principal.actor_id)
    except CaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CaseClosedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{case_id}/status", response_model=CaseDetailResponse)
def update_case_status(
    case_id: str,
    payload: CaseStatusUpdate,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    try:
        return container.case_repo.update_status(case_id, payload.status, actor=principal.actor_id)
    except CaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CaseClosedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{case_id}/notes", response_model=CaseDetailResponse)
def add_case_note(
    case_id: str,
    payload: CaseNoteCreate,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    try:
        return container.case_repo.add_note(case_id, payload.body, actor=principal.actor_id)
    except CaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CaseClosedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{case_id}/close", response_model=CaseDetailResponse)
def close_case(
    case_id: str,
    payload: CaseCloseRequest,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> CaseDetailResponse:
    try:
        return container.case_repo.close_case(
            case_id,
            disposition=payload.disposition,
            summary=payload.summary,
            actor=principal.actor_id,
        )
    except CaseNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except CaseClosedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
