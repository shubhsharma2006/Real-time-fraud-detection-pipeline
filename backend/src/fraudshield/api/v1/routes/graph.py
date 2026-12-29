"""Component 4 Graph-Based Fraud Detection API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, require_viewer
from fraudshield.schemas.graph import EntityGraphResponse, EntityType, FraudRingSummary

router = APIRouter(prefix="/graph", tags=["Graph Detection"])


@router.get(
    "/entity/{entity_type}/{entity_id}",
    response_model=EntityGraphResponse,
)
def get_entity_graph(
    entity_type: EntityType,
    entity_id: str,
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> EntityGraphResponse:
    """Return bounded 2-hop subgraph and risk assessment for any entity."""
    return container.graph_service.get_entity_graph(entity_type, entity_id)


@router.get("/rings", response_model=list[FraudRingSummary])
def list_fraud_rings(
    limit: int = Query(default=20, ge=1, le=100),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> list[FraudRingSummary]:
    """List top suspicious shared-device / shared-IP clusters ranked by risk."""
    return container.graph_service.list_suspicious_rings(limit=limit)
