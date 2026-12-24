"""Controlled DLQ replay service with validation, duplicate safety, retries, and audit log."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.audit import DLQReplayAuditRecord
from fraudshield.repositories.cache_repo import CacheRepository
from fraudshield.repositories.transaction_repo import TransactionRepository
from fraudshield.schemas.detection import HybridDetectionResponse

logger = logging.getLogger("fraudshield.dlq")


class DLQReplayService:
    """Validates, replays, and audits failed audit messages from the DLQ."""

    def __init__(
        self,
        cache_repo: CacheRepository,
        transaction_repo: TransactionRepository,
        session_factory: sessionmaker[Session],
        max_retries: int = 2,
    ) -> None:
        self.cache_repo = cache_repo
        self.transaction_repo = transaction_repo
        self._session_factory = session_factory
        self.max_retries = max_retries

    def status(self) -> dict[str, Any]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(DLQReplayAuditRecord)
                .order_by(DLQReplayAuditRecord.timestamp.desc())
                .limit(20)
            ).all()
            audits = [
                {
                    "replay_id": r.replay_id,
                    "actor": r.actor,
                    "attempted": r.attempted,
                    "replayed": r.replayed,
                    "skipped_invalid": r.skipped_invalid,
                    "failed": r.failed,
                    "timestamp": r.timestamp.isoformat(),
                }
                for r in rows
            ]
        return {"dlq_size": self.cache_repo.dlq_size(), "recent_replays": audits}

    def replay(
        self,
        actor: str,
        limit: int = 50,
        discard_invalid: bool = True,
    ) -> dict[str, Any]:
        batch = self.cache_repo.read_dlq_batch(count=limit)
        attempted = len(batch)
        replayed = 0
        skipped_invalid = 0
        failed = 0
        details: list[dict[str, Any]] = []

        for msg_id, payload in batch:
            # 1. Strict schema validation before touching DB
            try:
                validated = HybridDetectionResponse.model_validate(payload)
                normalized = validated.model_dump(mode="json")
                normalized["device_id"] = str(payload.get("device_id", "dev_unknown"))
            except ValidationError as exc:
                skipped_invalid += 1
                if discard_invalid:
                    self.cache_repo.remove_dlq_entry(msg_id)
                details.append(
                    {"msg_id": msg_id, "status": "skipped_invalid", "error": str(exc.errors()[0]["msg"])}
                )
                continue

            # 2. Duplicate-safe persistence with bounded retries
            persisted = False
            last_err = ""
            for _attempt in range(self.max_retries):
                try:
                    self.transaction_repo.save_detection(normalized)
                    persisted = True
                    break
                except Exception as exc:
                    last_err = str(exc)

            if persisted:
                self.cache_repo.remove_dlq_entry(msg_id)
                replayed += 1
                details.append({"msg_id": msg_id, "status": "replayed", "transaction_id": validated.transaction_id})
            else:
                failed += 1
                details.append({"msg_id": msg_id, "status": "failed", "error": last_err})

        replay_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            session.add(
                DLQReplayAuditRecord(
                    replay_id=replay_id,
                    actor=actor,
                    attempted=attempted,
                    replayed=replayed,
                    skipped_invalid=skipped_invalid,
                    failed=failed,
                    details_json=json.dumps(details),
                    timestamp=now,
                )
            )
            session.commit()

        logger.info(
            "DLQ replay completed (replay_id=%s, actor=%s, attempted=%d, replayed=%d, skipped_invalid=%d, failed=%d)",
            replay_id,
            actor,
            attempted,
            replayed,
            skipped_invalid,
            failed,
        )
        return {
            "replay_id": replay_id,
            "actor": actor,
            "attempted": attempted,
            "replayed": replayed,
            "skipped_invalid": skipped_invalid,
            "failed": failed,
            "remaining_dlq_size": self.cache_repo.dlq_size(),
            "details": details,
        }
