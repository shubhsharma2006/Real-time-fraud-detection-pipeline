"""Enterprise rule engine & blocklist administration routes (RBAC-protected)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import (
    AuthPrincipal,
    enforce_admin_rate_limit,
    require_admin,
    require_viewer,
)
from fraudshield.schemas.rule import (
    BlocklistCreate,
    BlocklistResponse,
    RuleAuditResponse,
    RuleCreate,
    RuleResponse,
    RuleUpdate,
)

router = APIRouter(prefix="/rules", tags=["Rule Engine"])


@router.get("", response_model=list[RuleResponse])
def list_rules(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> list[RuleResponse]:
    return container.rule_service.list_rules()


@router.post("", response_model=RuleResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(enforce_admin_rate_limit)])
def create_rule(
    payload: RuleCreate,
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> RuleResponse:
    return container.rule_service.create_rule(payload, actor=principal.actor_id)


@router.patch("/{rule_id}", response_model=RuleResponse, dependencies=[Depends(enforce_admin_rate_limit)])
def update_rule(
    rule_id: str,
    payload: RuleUpdate,
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> RuleResponse:
    return container.rule_service.update_rule(rule_id, payload, actor=principal.actor_id)


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(enforce_admin_rate_limit)])
def delete_rule(
    rule_id: str,
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> None:
    container.rule_service.delete_rule(rule_id, actor=principal.actor_id)


@router.get("/audit", response_model=list[RuleAuditResponse])
def list_rule_audit(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> list[RuleAuditResponse]:
    return container.rule_service.list_audit_log()


@router.get("/blocklist", response_model=list[BlocklistResponse])
def list_blocklist(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> list[BlocklistResponse]:
    return container.rule_service.list_blocklist()


@router.post("/blocklist", response_model=BlocklistResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(enforce_admin_rate_limit)])
def add_blocklist(
    payload: BlocklistCreate,
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> BlocklistResponse:
    return container.rule_service.add_blocklist(payload, actor=principal.actor_id)
