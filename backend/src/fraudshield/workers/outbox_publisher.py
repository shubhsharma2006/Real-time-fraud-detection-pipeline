"""Transactional Outbox Publisher: delivers pending DB events to Redis Streams / Event Bus."""

from __future__ import annotations

import json
import logging
import threading

from fraudshield.models.alert import EventOutboxRecord
from fraudshield.repositories.alert_repo import AlertRepository
from fraudshield.repositories.cache_repo import CacheRepository

logger = logging.getLogger("fraudshield.outbox")


class OutboxPublisher:
    """Polls event_outbox with SKIP LOCKED and publishes to live stream with MAX_ATTEMPTS."""

    def __init__(
        self,
        alert_repo: AlertRepository,
        cache_repo: CacheRepository,
        poll_interval_sec: float = 0.15,
        max_attempts: int = 5,
    ) -> None:
        self.alert_repo = alert_repo
        self.cache_repo = cache_repo
        self.poll_interval_sec = poll_interval_sec
        self.max_attempts = max_attempts
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _publish_row(self, row: EventOutboxRecord) -> None:
        payload = json.loads(row.payload_json)
        self.cache_repo.publish_live_event(
            seq_id=row.seq_id,
            event_id=row.event_id,
            event_type=row.event_type,
            payload=payload,
        )

    def publish_pending_once(self, batch_size: int = 50) -> int:
        """Claim and publish pending outbox rows safely across replicas. Returns published count."""
        published, failed = self.alert_repo.claim_and_publish_pending(
            publish_fn=self._publish_row,
            batch_size=batch_size,
            max_attempts=self.max_attempts,
        )
        if failed > 0:
            logger.error(
                "OutboxPublisher marked %d poison event(s) as FAILED after %d attempts",
                failed,
                self.max_attempts,
            )
        return published

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="outbox-publisher", daemon=True)
        self._thread.start()

    def stop(self, drain: bool = True) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        if drain:
            self.publish_pending_once(batch_size=100)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            count = self.publish_pending_once()
            if count == 0:
                self._stop_event.wait(self.poll_interval_sec)
