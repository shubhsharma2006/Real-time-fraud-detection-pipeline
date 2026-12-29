"""Reliable background audit worker with exponential backoff retries and Dead-Letter Queue."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

import pandas as pd

from fraudshield.core.config import get_settings
from fraudshield.models.base import build_engine, init_db
from fraudshield.repositories.alert_repo import AlertRepository
from fraudshield.repositories.cache_repo import CacheRepository, RedisCacheRepository
from fraudshield.repositories.explanation_repo import ExplanationRepository
from fraudshield.repositories.transaction_repo import TransactionRepository
from fraudshield.schemas.detection import HybridDetectionResponse
from fraudshield.schemas.transaction import TransactionRequest
from fraudshield.services.alert_service import AlertingService
from fraudshield.services.explainer_service import ExplainerService
from fraudshield.services.graph_service import GraphService
from ml.features import FEATURE_ORDER

logger = logging.getLogger("fraudshield.worker")


class AuditWorker:
    """Consumes audit events from CacheRepository and persists them idempotently."""

    def __init__(
        self,
        cache_repo: CacheRepository,
        transaction_repo: TransactionRepository,
        alert_service: AlertingService | None = None,
        explainer_service: ExplainerService | None = None,
        explanation_repo: ExplanationRepository | None = None,
        graph_service: GraphService | None = None,
        max_retries: int = 3,
        base_backoff_sec: float = 0.05,
        poll_interval_sec: float = 0.1,
    ) -> None:
        self.cache_repo = cache_repo
        self.transaction_repo = transaction_repo
        self.alert_service = alert_service
        self.explainer_service = explainer_service
        self.explanation_repo = explanation_repo
        self.graph_service = graph_service
        self.max_retries = max_retries
        self.base_backoff_sec = base_backoff_sec
        self.poll_interval_sec = poll_interval_sec
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def process_once(self, batch_size: int = 20) -> int:
        """Process one batch of queued audit events. Returns count processed (including DLQ)."""
        batch = self.cache_repo.read_audit_batch(count=batch_size)
        for msg_id, payload in batch:
            self._process_message(msg_id, payload)
        return len(batch)

    def _process_message(self, msg_id: str, payload: dict[str, Any]) -> None:
        last_exc: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                self.transaction_repo.save_detection(payload)
                if self.alert_service is not None and "alert_context" in payload:
                    ctx = payload["alert_context"]
                    txn = TransactionRequest.model_validate(ctx["txn"])
                    resp = HybridDetectionResponse.model_validate(payload)
                    self.alert_service.evaluate_and_record(
                        txn=txn,
                        response=resp,
                        velocity_count=int(ctx.get("velocity_count", 1)),
                        velocity_available=bool(ctx.get("velocity_available", True)),
                    )
                if self.graph_service is not None and "alert_context" in payload:
                    g_txn = TransactionRequest.model_validate(payload["alert_context"]["txn"])
                    self.graph_service.record_transaction(
                        g_txn,
                        is_fraud=(payload.get("decision") == "BLOCK"),
                    )
                if (
                    self.explainer_service is not None
                    and self.explanation_repo is not None
                    and payload.get("decision") in ("REVIEW", "BLOCK")
                    and "features" in payload
                ):
                    resp_obj = HybridDetectionResponse.model_validate(payload)
                    feat_dict = payload["features"]
                    if resp_obj.model_version == "raw_payment_v1" or not set(FEATURE_ORDER).issubset(feat_dict.keys()):
                        exp = self.explainer_service.explain_raw(
                            transaction_id=resp_obj.transaction_id,
                            raw_features=feat_dict,
                            decision=resp_obj.decision,
                            final_risk_score=resp_obj.final_risk_score,
                            triggered_rules=resp_obj.pillars.triggered_rules,
                            model_version=resp_obj.model_version,
                        )
                    else:
                        feat_df = pd.DataFrame([feat_dict])
                        exp = self.explainer_service.explain(
                            transaction_id=resp_obj.transaction_id,
                            features=feat_df,
                            decision=resp_obj.decision,
                            final_risk_score=resp_obj.final_risk_score,
                            triggered_rules=resp_obj.pillars.triggered_rules,
                        )
                    self.explanation_repo.save_explanation(exp)
                self.cache_repo.ack_audit(msg_id)
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Audit persistence failed (msg_id=%s, attempt=%d/%d): %s",
                    msg_id,
                    attempt,
                    self.max_retries,
                    exc,
                )
                if attempt < self.max_retries:
                    time.sleep(self.base_backoff_sec * (2 ** (attempt - 1)))

        # Persistent failure -> route to Dead-Letter Queue (never silently drop)
        err_msg = str(last_exc) if last_exc else "Unknown persistence error"
        logger.error("Moving audit event msg_id=%s to DLQ after %d retries: %s", msg_id, self.max_retries, err_msg)
        self.cache_repo.push_dlq(msg_id, payload, err_msg)

    def start(self) -> None:
        """Start background polling thread (for local in-process mode)."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="audit-worker", daemon=True)
        self._thread.start()

    def stop(self, drain: bool = True) -> None:
        """Stop background thread, optionally draining remaining queued events."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if drain:
            while self.process_once() > 0:
                pass

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            processed = self.process_once()
            if processed == 0:
                self._stop_event.wait(self.poll_interval_sec)


def run_standalone_worker() -> None:
    """CLI entrypoint for distributed worker container (Redis + PostgreSQL)."""
    settings = get_settings()
    engine = build_engine(settings)
    session_factory = init_db(engine)
    txn_repo = TransactionRepository(session_factory)
    alert_repo = AlertRepository(session_factory)
    cache_repo = RedisCacheRepository(
        redis_url=settings.REDIS_URL,
        default_ttl=settings.IDEMPOTENCY_TTL_SECONDS,
        default_window=settings.VELOCITY_WINDOW_SECONDS,
    )
    alert_svc = AlertingService(
        alert_repo=alert_repo,
        cache_repo=cache_repo,
        cooldown_seconds=settings.ALERT_COOLDOWN_SECONDS,
        trusted_ips=set(settings.TRUSTED_SHARED_IPS),
        trusted_devices=set(settings.TRUSTED_SHARED_DEVICES),
    )
    worker = AuditWorker(
        cache_repo=cache_repo,
        transaction_repo=txn_repo,
        alert_service=alert_svc,
        base_backoff_sec=0.2,
    )
    logger.info("Standalone AuditWorker started (redis=%s)", settings.REDIS_URL)
    try:
        while True:
            worker.process_once(batch_size=50)
    except KeyboardInterrupt:
        logger.info("Standalone AuditWorker stopping")


if __name__ == "__main__":
    run_standalone_worker()
