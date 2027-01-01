"""Enterprise rule engine & blocklist administration routes (RBAC-protected)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, status

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import (
    AuthPrincipal,
    enforce_admin_rate_limit,
    require_admin,
    require_analyst,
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


@router.post("/simulate")
def simulate_rule_backtest(
    payload: RuleCreate,
    limit: int = Query(default=200, ge=1, le=500),
    _principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Backtest a candidate rule read-only against historical stored transactions."""
    txns, _ = container.transaction_repo.list_transactions(limit=limit, offset=0)
    matched: list[str] = []
    matched_amount_usd = 0.0
    by_decision: dict[str, int] = {"APPROVE": 0, "REVIEW": 0, "CHALLENGE": 0, "BLOCK": 0}

    for t in txns:
        hit = False
        if payload.condition_type == "AMOUNT_USD_GT":
            hit = t.amount_usd > payload.threshold
        elif payload.condition_type == "ODD_HOUR_AND_AMOUNT_GT":
            hr = t.timestamp.hour
            hit = (0 <= hr <= 4) and (t.amount_usd > payload.threshold)
        elif payload.condition_type == "VELOCITY_COUNT_GT":
            # Historical velocity proxy using rule_score when exact counter is absent
            hit = t.rule_score >= 0.35

        if hit:
            matched.append(t.transaction_id)
            matched_amount_usd += t.amount_usd
            by_decision[t.decision] = by_decision.get(t.decision, 0) + 1

    total = len(txns)
    return {
        "rule_id": payload.rule_id,
        "total_evaluated": total,
        "matched_count": len(matched),
        "match_rate": round(len(matched) / total, 4) if total else 0.0,
        "matched_amount_usd": round(matched_amount_usd, 2),
        "by_current_decision": by_decision,
        "sample_transaction_ids": matched[:10],
    }
