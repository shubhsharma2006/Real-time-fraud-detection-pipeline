"""Model registry, model card inspection, and hot-swap/rollback endpoints."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.exceptions import ModelNotFoundError
from fraudshield.core.security import AuthPrincipal, require_admin, require_viewer
from ml.monitor_drift import compute_feature_drift, evaluate_challenger_promotion
from ml.retrain_from_cases import retrain_challenger_from_cases
import pandas as pd

router = APIRouter(prefix="/models", tags=["Model Registry"])


@router.get("")
def list_models(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    artifacts_dir = container.settings.ARTIFACTS_DIR
    versions: list[dict[str, Any]] = []
    if artifacts_dir.exists():
        for child in sorted(artifacts_dir.iterdir()):
            card_path = child / "model_card.json"
            if child.is_dir() and card_path.exists():
                card = json.loads(card_path.read_text(encoding="utf-8"))
                versions.append(
                    {
                        "version": child.name,
                        "is_active": child.name == container.hybrid_service.model_version,
                        "trained_on": card.get("trained_on"),
                        "created_at": card.get("created_at"),
                        "schema_hash": card.get("schema_hash"),
                    }
                )
    return {
        "active_version": container.hybrid_service.model_version,
        "versions": versions,
    }


@router.get("/active")
def get_active_model_card(
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    version = container.hybrid_service.model_version
    card_path = container.settings.ARTIFACTS_DIR / version / "model_card.json"
    if not card_path.exists():
        raise ModelNotFoundError(f"Model card not found for active version '{version}'.")
    return json.loads(card_path.read_text(encoding="utf-8"))


@router.post("/{version}/activate")
def activate_model_version(
    version: str,
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Admin-only model promotion or rollback."""
    previous = container.hybrid_service.model_version
    container.hybrid_service.switch_model_version(
        version,
        verify_integrity=container.settings.VERIFY_ARTIFACT_CHECKSUMS,
    )
    return {
        "status": "activated",
        "previous_version": previous,
        "active_version": version,
        "activated_by": principal.actor_id,
    }


@router.get("/compare")
def compare_models(
    champion: str = Query(..., min_length=1),
    challenger: str = Query(..., min_length=1),
    min_pr_auc_delta: float = Query(default=0.0, ge=-1.0, le=1.0),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Compare a challenger model against a champion using the MLOps promotion gate."""
    art = container.settings.ARTIFACTS_DIR
    champ_path = art / champion / "model_card.json"
    chall_path = art / challenger / "model_card.json"
    if not champ_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Champion '{champion}' not found.")
    if not chall_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Challenger '{challenger}' not found.")

    def _pick_hybrid_metrics(card: dict[str, Any]) -> dict[str, Any]:
        evals = card.get("evaluations", {})
        for key in ("raw_payment_metrics", "public_baseline_metrics", "synthetic_scenario_metrics"):
            block = evals.get(key, {})
            if "hybrid_ml_fusion" in block:
                return block["hybrid_ml_fusion"]
        return {}

    champ_card = json.loads(champ_path.read_text(encoding="utf-8"))
    chall_card = json.loads(chall_path.read_text(encoding="utf-8"))
    result = evaluate_challenger_promotion(
        _pick_hybrid_metrics(champ_card),
        _pick_hybrid_metrics(chall_card),
        min_pr_auc_delta=min_pr_auc_delta,
    )
    return {
        "champion": champion,
        "challenger": challenger,
        **result,
    }


@router.get("/{version}/drift")
def get_model_drift(
    version: str,
    sample_limit: int = Query(default=200, ge=1, le=1000),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Compute PSI feature drift between a model's baseline histograms and recent stored transactions."""
    hist_path = container.settings.ARTIFACTS_DIR / version / "baseline_histograms.json"
    if not hist_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"baseline_histograms.json not found for model '{version}'.",
        )
    histograms = json.loads(hist_path.read_text(encoding="utf-8"))
    summaries, _ = container.transaction_repo.list_transactions(limit=sample_limit, offset=0)
    rows: list[dict[str, Any]] = []
    for s in summaries:
        rec = container.transaction_repo.get_transaction_record(s.transaction_id)
        if rec is not None and rec.features_json:
            rows.append(json.loads(rec.features_json))
    if not rows:
        return {"overall_status": "NO_DATA", "max_psi": 0.0, "n_samples": 0, "features": {}}
    return compute_feature_drift(histograms, pd.DataFrame(rows))


@router.post("/retrain")
def retrain_from_investigation_cases(
    challenger_version: str = Query(default="raw_payment_feedback_v1", min_length=2, max_length=64),
    champion_version: str = Query(default="raw_payment_v1", min_length=2, max_length=64),
    min_samples: int = Query(default=20, ge=10, le=10000),
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Admin-only closed-loop retraining using Component 5 closed case dispositions."""
    result = retrain_challenger_from_cases(
        container.transaction_repo._session_factory,
        challenger_version=challenger_version,
        champion_version=champion_version,
        artifacts_root=container.settings.ARTIFACTS_DIR,
        min_samples=min_samples,
    )
    return {"triggered_by": principal.actor_id, **result}


@router.post("/{version}/shadow")
def configure_shadow_model(
    version: str,
    principal: AuthPrincipal = Depends(require_admin),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Attach a silent shadow challenger model (or 'off' to disable)."""
    try:
        active_shadow = container.hybrid_service.set_shadow_model(version)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return {
        "status": "shadow_updated",
        "shadow_version": active_shadow,
        "updated_by": principal.actor_id,
    }


@router.get("/shadow/report")
def get_shadow_report(
    limit: int = Query(default=200, ge=1, le=1000),
    _principal: AuthPrincipal = Depends(require_viewer),
    container: ServiceContainer = Depends(get_container),
) -> dict[str, Any]:
    """Compare live champion vs. silent shadow predictions."""
    return {
        "active_shadow_version": container.hybrid_service.shadow_version,
        **container.enterprise_v2_repo.get_shadow_report(limit=limit),
    }
