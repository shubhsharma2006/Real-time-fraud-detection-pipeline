"""Health, readiness, and metrics endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status

from fraudshield.api.dependencies import ServiceContainer, get_container
from fraudshield.core.metrics import metrics_registry
from fraudshield.core.security import AuthPrincipal, require_viewer
from fraudshield.schemas.common import HealthStatus

router = APIRouter(tags=["Health & Metrics"])


@router.get("/health/live", response_model=HealthStatus)
def liveness(container: ServiceContainer = Depends(get_container)) -> HealthStatus:
    return HealthStatus(
        status="ok",
        service=container.settings.APP_NAME,
        version=container.settings.APP_VERSION,
        checks={"process": "alive"},
    )


@router.get("/health/ready", response_model=HealthStatus)
def readiness(container: ServiceContainer = Depends(get_container)) -> HealthStatus:
    db_status = "ok"
    try:
        container.transaction_repo.list_transactions(limit=1, offset=0)
    except Exception:
        db_status = "error"

    redis_status = "local_in_memory"
    if not container.settings.LOCAL_MODE:
        try:
            container.cache_repo.dlq_size()  # lightweight ping/xlen check
            redis_status = "ok"
        except Exception:
            redis_status = "degraded"

    if db_status != "ok":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Primary database unavailable",
        )

    overall = "degraded" if redis_status == "degraded" else "ready"
    checks = {
        "supervised_model": (
            f"ready:{container.supervised_service.model_version}"
            if container.supervised_service.model is not None
            else "not_loaded"
        ),
        "anomaly_detector": (
            f"ready:{container.anomaly_service.model_version}"
            if container.anomaly_service.bundle is not None
            else "not_loaded"
        ),
        "rule_engine": f"ready:{len(container.rule_service.list_rules())}_rules",
        "database": db_status,
        "redis": redis_status,
        "mode": "local" if container.settings.LOCAL_MODE else "distributed",
    }
    return HealthStatus(
        status=overall,
        service=container.settings.APP_NAME,
        version=container.settings.APP_VERSION,
        checks=checks,
    )


@router.get("/metrics")
def get_metrics(_principal: AuthPrincipal = Depends(require_viewer)) -> dict[str, Any]:
    return metrics_registry.snapshot()


@router.get("/metrics/prometheus")
def get_metrics_prometheus(_principal: AuthPrincipal = Depends(require_viewer)) -> Response:
    return Response(
        content=metrics_registry.to_prometheus_text(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )
