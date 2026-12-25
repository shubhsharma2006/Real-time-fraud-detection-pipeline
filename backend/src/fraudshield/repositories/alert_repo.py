"""SQLAlchemy repository for Fraud Alerts, Transactional Outbox, and Alert Config."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import uuid
from typing import Any, Callable, cast

from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.alert import AlertConfigRecord, AlertRecord, EventOutboxRecord
from fraudshield.schemas.alert import AlertConfigResponse, AlertConfigUpdate, AlertResponse


class AlertConflictError(Exception):
    """Raised when an alert state transition conflicts with another analyst's update."""


class AlertNotFoundError(Exception):
    """Raised when an alert_id does not exist."""


def _to_alert_response(r: AlertRecord) -> AlertResponse:
    return AlertResponse(
        alert_id=r.alert_id,
        event_id=r.event_id,
        transaction_id=r.transaction_id,
        alert_type=r.alert_type,  # type: ignore[arg-type]
        account_id=r.account_id,
        device_id=r.device_id,
        ip_address=r.ip_address,
        severity=r.severity,  # type: ignore[arg-type]
        risk_score=r.risk_score,
        decision=r.decision,
        reason=r.reason,
        metadata=json.loads(r.metadata_json or "{}"),
        occurrence_count=r.occurrence_count,
        first_seen_at=r.first_seen_at or r.created_at,
        last_seen_at=r.last_seen_at or r.updated_at,
        status=r.status,  # type: ignore[arg-type]
        acknowledged_by=r.acknowledged_by,
        acknowledged_at=r.acknowledged_at,
        resolved_by=r.resolved_by,
        resolved_at=r.resolved_at,
        created_at=r.created_at,
        updated_at=r.updated_at,
    )


class AlertRepository:
    """Atomic persistence for alerts, transactional outbox events, and thresholds."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory
        self._ensure_default_config()

    def _ensure_default_config(self) -> None:
        with self._session_factory() as session:
            if session.get(AlertConfigRecord, 1) is None:
                session.add(AlertConfigRecord(id=1))
                session.commit()

    def get_config(self) -> AlertConfigResponse:
        with self._session_factory() as session:
            row = session.get(AlertConfigRecord, 1)
            if row is None:
                row = AlertConfigRecord(id=1)
                session.add(row)
                session.commit()
            return AlertConfigResponse(
                medium_risk_threshold=row.medium_risk_threshold,
                high_risk_threshold=row.high_risk_threshold,
                critical_risk_threshold=row.critical_risk_threshold,
                velocity_alert_count=row.velocity_alert_count,
                shared_device_ip_threshold=row.shared_device_ip_threshold,
                updated_at=row.updated_at,
            )

    def update_config(self, payload: AlertConfigUpdate) -> AlertConfigResponse:
        with self._session_factory() as session:
            row = session.get(AlertConfigRecord, 1)
            if row is None:
                row = AlertConfigRecord(id=1)
                session.add(row)
            row.medium_risk_threshold = payload.medium_risk_threshold
            row.high_risk_threshold = payload.high_risk_threshold
            row.critical_risk_threshold = payload.critical_risk_threshold
            row.velocity_alert_count = payload.velocity_alert_count
            row.shared_device_ip_threshold = payload.shared_device_ip_threshold
            row.updated_at = datetime.now(timezone.utc)
            session.commit()
            return AlertConfigResponse(
                medium_risk_threshold=row.medium_risk_threshold,
                high_risk_threshold=row.high_risk_threshold,
                critical_risk_threshold=row.critical_risk_threshold,
                velocity_alert_count=row.velocity_alert_count,
                shared_device_ip_threshold=row.shared_device_ip_threshold,
                updated_at=row.updated_at,
            )

    def save_transaction_and_alerts_atomic(
        self,
        txn_event_payload: dict[str, Any],
        candidate_alerts: list[dict[str, Any]],
        cooldown_seconds: int = 300,
    ) -> list[AlertResponse]:
        """Persist transaction_scored outbox event + deduplicated/grouped alerts + outbox events."""
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(seconds=cooldown_seconds)
        saved_alerts: list[AlertResponse] = []

        with self._session_factory() as session:
            # 1. Always enqueue transaction_scored in the outbox
            txn_evt_id = str(uuid.uuid4())
            session.add(
                EventOutboxRecord(
                    event_id=txn_evt_id,
                    event_type="transaction_scored",
                    payload_json=json.dumps(txn_event_payload),
                    status="PENDING",
                    attempt_count=0,
                    created_at=now,
                )
            )
            session.flush()

            # 2. Insert or group each alert idempotently
            for item in candidate_alerts:
                existing_txn = session.scalars(
                    select(AlertRecord).where(
                        AlertRecord.transaction_id == item["transaction_id"],
                        AlertRecord.alert_type == item["alert_type"],
                    )
                ).first()
                if existing_txn is not None:
                    continue

                # Burst grouping: group by alert_type + relevant key (device_id for SUSPICIOUS_DEVICE_IP, else account_id)
                if cooldown_seconds > 0:
                    group_stmt = select(AlertRecord).where(
                        AlertRecord.alert_type == item["alert_type"],
                        AlertRecord.status == "OPEN",
                        AlertRecord.last_seen_at >= cutoff,
                    )
                    if item["alert_type"] == "SUSPICIOUS_DEVICE_IP":
                        group_stmt = group_stmt.where(AlertRecord.device_id == item["device_id"])
                    else:
                        group_stmt = group_stmt.where(AlertRecord.account_id == item["account_id"])

                    recent_open = session.scalars(
                        group_stmt.order_by(AlertRecord.last_seen_at.desc())
                        .limit(1)
                        .with_for_update()
                    ).first()
                    if recent_open is not None:
                        meta = json.loads(recent_open.metadata_json or "{}")
                        txn_ids = list(meta.get("transaction_ids", [recent_open.transaction_id]))
                        if item["transaction_id"] not in txn_ids:
                            txn_ids.append(item["transaction_id"])
                        meta["transaction_ids"] = txn_ids[-100:]
                        meta["latest_transaction_id"] = item["transaction_id"]

                        new_count = recent_open.occurrence_count + 1
                        session.execute(
                            update(AlertRecord)
                            .where(AlertRecord.alert_id == recent_open.alert_id, AlertRecord.status == "OPEN")
                            .values(
                                occurrence_count=AlertRecord.occurrence_count + 1,
                                risk_score=max(recent_open.risk_score, float(item["risk_score"])),
                                last_seen_at=now,
                                updated_at=now,
                                metadata_json=json.dumps(meta),
                                reason=f"{item['reason']} (grouped x{new_count})",
                            )
                        )
                        session.expire(recent_open)
                        refreshed = session.get(AlertRecord, recent_open.alert_id)
                        assert refreshed is not None
                        grouped_resp = _to_alert_response(refreshed)
                        saved_alerts.append(grouped_resp)
                        session.add(
                            EventOutboxRecord(
                                event_id=str(uuid.uuid4()),
                                event_type="alert_created",
                                payload_json=grouped_resp.model_dump_json(),
                                status="PENDING",
                                attempt_count=0,
                                created_at=now,
                            )
                        )
                        continue

                alert_evt_id = str(uuid.uuid4())
                alert_id = str(uuid.uuid4())
                meta_new = dict(item.get("metadata", {}))
                meta_new["transaction_ids"] = [item["transaction_id"]]
                rec = AlertRecord(
                    alert_id=alert_id,
                    event_id=alert_evt_id,
                    transaction_id=item["transaction_id"],
                    alert_type=item["alert_type"],
                    account_id=item["account_id"],
                    device_id=item["device_id"],
                    ip_address=item["ip_address"],
                    severity=item["severity"],
                    risk_score=float(item["risk_score"]),
                    decision=item["decision"],
                    reason=item["reason"],
                    metadata_json=json.dumps(meta_new),
                    occurrence_count=1,
                    first_seen_at=now,
                    last_seen_at=now,
                    status="OPEN",
                    created_at=now,
                    updated_at=now,
                )
                try:
                    with session.begin_nested():
                        session.add(rec)
                        session.flush()
                except IntegrityError:
                    continue

                alert_resp = _to_alert_response(rec)
                saved_alerts.append(alert_resp)
                session.add(
                    EventOutboxRecord(
                        event_id=alert_evt_id,
                        event_type="alert_created",
                        payload_json=alert_resp.model_dump_json(),
                        status="PENDING",
                        attempt_count=0,
                        created_at=now,
                    )
                )

            session.commit()
        return saved_alerts

    def list_alerts(
        self,
        severity: str | None = None,
        status_filter: str | None = None,
        alert_type: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AlertResponse], int]:
        with self._session_factory() as session:
            stmt = select(AlertRecord)
            count_stmt = select(func.count()).select_from(AlertRecord)
            if severity:
                stmt = stmt.where(AlertRecord.severity == severity)
                count_stmt = count_stmt.where(AlertRecord.severity == severity)
            if status_filter:
                stmt = stmt.where(AlertRecord.status == status_filter)
                count_stmt = count_stmt.where(AlertRecord.status == status_filter)
            if alert_type:
                stmt = stmt.where(AlertRecord.alert_type == alert_type)
                count_stmt = count_stmt.where(AlertRecord.alert_type == alert_type)

            total = int(session.scalar(count_stmt) or 0)
            rows = session.scalars(
                stmt.order_by(AlertRecord.created_at.desc()).offset(offset).limit(limit)
            ).all()
            return [_to_alert_response(r) for r in rows], total

    def acknowledge_alert_atomic(self, alert_id: str, actor: str) -> AlertResponse:
        """Atomically transition OPEN -> ACKNOWLEDGED and emit outbox event."""
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            existing = session.get(AlertRecord, alert_id)
            if existing is None:
                raise AlertNotFoundError(f"Alert '{alert_id}' not found.")

            res = cast(
                CursorResult[Any],
                session.execute(
                    update(AlertRecord)
                    .where(AlertRecord.alert_id == alert_id, AlertRecord.status == "OPEN")
                    .values(
                        status="ACKNOWLEDGED",
                        acknowledged_by=actor,
                        acknowledged_at=now,
                        updated_at=now,
                    )
                ),
            )
            if (res.rowcount or 0) == 0:
                session.rollback()
                raise AlertConflictError(
                    f"Alert '{alert_id}' is already {existing.status} (by {existing.acknowledged_by or existing.resolved_by})."
                )

            session.expire_all()
            updated = session.get(AlertRecord, alert_id)
            assert updated is not None
            resp = _to_alert_response(updated)
            session.add(
                EventOutboxRecord(
                    event_id=str(uuid.uuid4()),
                    event_type="alert_acknowledged",
                    payload_json=resp.model_dump_json(),
                    status="PENDING",
                    attempt_count=0,
                    created_at=now,
                )
            )
            session.commit()
            return resp

    def resolve_alert_atomic(self, alert_id: str, actor: str) -> AlertResponse:
        """Atomically transition OPEN|ACKNOWLEDGED -> RESOLVED and emit outbox event."""
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            existing = session.get(AlertRecord, alert_id)
            if existing is None:
                raise AlertNotFoundError(f"Alert '{alert_id}' not found.")

            res = cast(
                CursorResult[Any],
                session.execute(
                    update(AlertRecord)
                    .where(
                        AlertRecord.alert_id == alert_id,
                        AlertRecord.status.in_(["OPEN", "ACKNOWLEDGED"]),
                    )
                    .values(
                        status="RESOLVED",
                        resolved_by=actor,
                        resolved_at=now,
                        updated_at=now,
                    )
                ),
            )
            if (res.rowcount or 0) == 0:
                session.rollback()
                raise AlertConflictError(f"Alert '{alert_id}' is already RESOLVED.")

            session.expire_all()
            updated = session.get(AlertRecord, alert_id)
            assert updated is not None
            resp = _to_alert_response(updated)
            session.add(
                EventOutboxRecord(
                    event_id=str(uuid.uuid4()),
                    event_type="alert_resolved",
                    payload_json=resp.model_dump_json(),
                    status="PENDING",
                    attempt_count=0,
                    created_at=now,
                )
            )
            session.commit()
            return resp

    # --- Outbox methods ---
    def claim_and_publish_pending(
        self,
        publish_fn: Callable[[EventOutboxRecord], None],
        batch_size: int = 50,
        max_attempts: int = 5,
    ) -> tuple[int, int]:
        """Claim PENDING outbox rows with SKIP LOCKED, publish, and dead-letter poison rows.

        Returns (published_count, failed_count).
        """
        published = 0
        failed = 0
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            rows = list(
                session.scalars(
                    select(EventOutboxRecord)
                    .where(EventOutboxRecord.status == "PENDING")
                    .order_by(EventOutboxRecord.seq_id.asc())
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                ).all()
            )
            for row in rows:
                try:
                    publish_fn(row)
                    row.status = "PUBLISHED"
                    row.published_at = now
                    published += 1
                except Exception:
                    row.attempt_count += 1
                    if row.attempt_count >= max_attempts:
                        row.status = "FAILED"
                        failed += 1
            session.commit()
        return published, failed

    def fetch_pending_outbox(self, limit: int = 50) -> list[EventOutboxRecord]:
        with self._session_factory() as session:
            return list(
                session.scalars(
                    select(EventOutboxRecord)
                    .where(EventOutboxRecord.status == "PENDING")
                    .order_by(EventOutboxRecord.seq_id.asc())
                    .limit(limit)
                ).all()
            )

    def mark_outbox_published(self, seq_id: int) -> None:
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            session.execute(
                update(EventOutboxRecord)
                .where(EventOutboxRecord.seq_id == seq_id)
                .values(status="PUBLISHED", published_at=now)
            )
            session.commit()

    def increment_outbox_attempt(self, seq_id: int) -> None:
        with self._session_factory() as session:
            row = session.get(EventOutboxRecord, seq_id)
            if row is not None:
                row.attempt_count += 1
                session.commit()

    def list_outbox_events_after(self, after_seq_id: int, limit: int = 50) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(EventOutboxRecord)
                .where(EventOutboxRecord.seq_id > after_seq_id)
                .order_by(EventOutboxRecord.seq_id.asc())
                .limit(limit)
            ).all()
            return [
                {
                    "seq_id": r.seq_id,
                    "event_id": r.event_id,
                    "event_type": r.event_type,
                    "payload": json.loads(r.payload_json),
                }
                for r in rows
            ]

    def list_recent_outbox_events(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(EventOutboxRecord)
                .order_by(EventOutboxRecord.seq_id.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "seq_id": r.seq_id,
                    "event_id": r.event_id,
                    "event_type": r.event_type,
                    "payload": json.loads(r.payload_json),
                }
                for r in reversed(rows)
            ]
