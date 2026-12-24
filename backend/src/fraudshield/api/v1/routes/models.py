"""Model registry, model card inspection, and hot-swap/rollback endpoints."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.exceptions import ModelNotFoundError
from fraudshield.core.security import AuthPrincipal, require_admin, require_viewer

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
