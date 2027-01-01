"""Hybrid fraud detection scoring endpoints."""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, enforce_rate_limit, require_analyst
from fraudshield.repositories.enterprise_v2_repo import ChallengeNotFoundError
from fraudshield.schemas.detection import BatchDetectionResponse, HybridDetectionResponse
from fraudshield.schemas.transaction import (
    BatchDetectionRequest,
    RawPaymentRequest,
    TransactionRequest,
)

router = APIRouter(prefix="/detect", tags=["Detection"])


@router.post(
    "",
    response_model=HybridDetectionResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def detect_single(
    payload: TransactionRequest,
    _principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> HybridDetectionResponse:
    """Evaluate a single transaction across Supervised ML, Anomaly Detection, and Rules."""
    return container.hybrid_service.evaluate(payload)


@router.post(
    "/batch",
    response_model=BatchDetectionResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def detect_batch(
    payload: BatchDetectionRequest,
    _principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> BatchDetectionResponse:
    """Evaluate a batch of up to 100 transactions."""
    start = time.perf_counter()
    results = [container.hybrid_service.evaluate(txn) for txn in payload.transactions]
    total_ms = round((time.perf_counter() - start) * 1000.0, 3)
    return BatchDetectionResponse(
        results=results,
        total_processed=len(results),
        total_latency_ms=total_ms,
    )


@router.post(
    "/raw",
    response_model=HybridDetectionResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def detect_raw_payment(
    payload: RawPaymentRequest,
    _principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> HybridDetectionResponse:
    """Evaluate a raw payment-gateway transaction without PCA V1..V28."""
    return container.hybrid_service.evaluate_raw(payload)


class ChallengeVerifyRequest(BaseModel):
    passed: bool


@router.post("/challenges/{challenge_id}/verify")
def verify_step_up_challenge(
    challenge_id: str,
    payload: ChallengeVerifyRequest,
    _principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Resolve a pending 3DS2/OTP step-up challenge."""
    try:
        return container.enterprise_v2_repo.verify_challenge(challenge_id, passed=payload.passed)
    except ChallengeNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
