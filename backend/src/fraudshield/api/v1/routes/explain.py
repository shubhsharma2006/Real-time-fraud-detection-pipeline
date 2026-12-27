"""Explainable AI (SHAP) endpoints for historical and ad-hoc transaction explanations."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
import pandas as pd

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.security import AuthPrincipal, require_analyst, require_viewer
from fraudshield.schemas.detection import TriggeredRuleDetail
from fraudshield.schemas.explanation import TransactionExplanationResponse
from fraudshield.schemas.transaction import TransactionRequest
from ml.features import FEATURE_ORDER

router = APIRouter(tags=["Explainable AI"])


@router.get(
    "/transactions/{transaction_id}/explain",
    response_model=TransactionExplanationResponse,
)
def explain_historical_transaction(
    transaction_id: str,
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> TransactionExplanationResponse:
    """Return cached SHAP explanation for a transaction, or compute and cache it on demand."""
    txn = container.transaction_repo.get_transaction_record(transaction_id)
    if txn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Transaction '{transaction_id}' not found.",
        )

    cached = container.explanation_repo.get_explanation(txn)
    if cached is not None:
        return cached

    if not txn.features_json:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Stored transaction has no feature payload available for explanation.",
        )

    feat_dict = json.loads(txn.features_json)
    rules = [TriggeredRuleDetail(**r) for r in json.loads(txn.triggered_rules_json or "[]")]
    if txn.model_version == "raw_payment_v1" or not set(FEATURE_ORDER).issubset(feat_dict.keys()):
        exp = container.explainer_service.explain_raw(
            transaction_id=txn.transaction_id,
            raw_features=feat_dict,
            decision=txn.decision,  # type: ignore[arg-type]
            final_risk_score=txn.final_risk_score,
            triggered_rules=rules,
            model_version=txn.model_version,
        )
    else:
        feat_df = pd.DataFrame([feat_dict])
        exp = container.explainer_service.explain(
            transaction_id=txn.transaction_id,
            features=feat_df,
            decision=txn.decision,  # type: ignore[arg-type]
            final_risk_score=txn.final_risk_score,
            triggered_rules=rules,
        )
    container.explanation_repo.save_explanation(exp)
    return exp


@router.post("/explain", response_model=TransactionExplanationResponse)
def explain_ad_hoc_transaction(
    payload: TransactionRequest,
    _principal: AuthPrincipal = Depends(require_analyst),
    container: ServiceContainer = Depends(get_container),
) -> TransactionExplanationResponse:
    """Evaluate and explain an ad-hoc transaction payload (zero DB/Redis/alert side effects)."""
    detection = container.hybrid_service.evaluate(payload, dry_run=True)
    feat_df = container.feature_service.build_features(payload)
    return container.explainer_service.explain(
        transaction_id=detection.transaction_id,
        features=feat_df,
        decision=detection.decision,
        final_risk_score=detection.final_risk_score,
        triggered_rules=detection.pillars.triggered_rules,
    )
