"""Chargeback webhook ingestion route for automated CONFIRMED_FRAUD labeling."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, require_analyst

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])


class ChargebackWebhookPayload(BaseModel):
    transaction_id: str = Field(min_length=1, max_length=64)
    reason_code: str = Field(default="10.4_OTHER_FRAUD", min_length=2, max_length=64)
    amount_usd: float = Field(gt=0.0)
    account_id: str = Field(default="acct_chargeback", max_length=128)


@router.post("/chargeback")
def ingest_chargeback(
    payload: ChargebackWebhookPayload,
    principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Record a card-network chargeback and auto-close a CONFIRMED_FRAUD case."""
    return container.enterprise_v2_repo.record_chargeback(
        transaction_id=payload.transaction_id,
        reason_code=payload.reason_code,
        amount_usd=payload.amount_usd,
        account_id=payload.account_id,
        actor=principal.actor_id,
    )
