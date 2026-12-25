"""SQLAlchemy repository for transaction audit records."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.transaction import TransactionRecord
from fraudshield.schemas.detection import (
    HybridDetectionResponse,
    PillarBreakdown,
    TransactionSummary,
    TriggeredRuleDetail,
)


class TransactionRepository:
    """Persists and queries scored transactions in SQLite or PostgreSQL."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def save_detection(self, payload: HybridDetectionResponse | dict[str, Any]) -> None:
        data = payload if isinstance(payload, dict) else payload.model_dump(mode="json")
        pillars = data["pillars"]
        txn_id = data["transaction_id"]
        idem_key = data.get("idempotency_key")

        with self._session_factory() as session:
            if session.get(TransactionRecord, txn_id) is not None:
                return
            if idem_key:
                existing_idem = session.scalars(
                    select(TransactionRecord).where(TransactionRecord.idempotency_key == idem_key)
                ).first()
                if existing_idem is not None:
                    return

            record = TransactionRecord(
                transaction_id=txn_id,
                idempotency_key=idem_key,
                account_id=data["account_id"],
                device_id=data.get("device_id", "dev_unknown"),
                amount_usd=float(data["amount_usd"]),
                currency=data["currency"],
                decision=data["decision"],
                final_risk_score=float(data["final_risk_score"]),
                supervised_score=float(pillars["supervised_score"]),
                anomaly_score=float(pillars["anomaly_score"]),
                rule_score=float(pillars["rule_score"]),
                triggered_rules_json=json.dumps(pillars.get("triggered_rules", [])),
                override_applied=pillars.get("override_applied"),
                features_json=json.dumps(data["features"]) if data.get("features") else None,
                model_version=data["model_version"],
                latency_ms=float(data["latency_ms"]),
            )
            session.add(record)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()

    def get_by_idempotency_key(self, key: str) -> HybridDetectionResponse | None:
        """Fallback idempotency lookup in persistent DB when Redis is unavailable."""
        with self._session_factory() as session:
            rec = session.scalars(
                select(TransactionRecord).where(TransactionRecord.idempotency_key == key)
            ).first()
            if rec is None:
                return None
            triggered = [
                TriggeredRuleDetail(**item)
                for item in json.loads(rec.triggered_rules_json or "[]")
            ]
            return HybridDetectionResponse(
                transaction_id=rec.transaction_id,
                idempotency_key=rec.idempotency_key,
                idempotent_replay=True,
                decision=rec.decision,  # type: ignore[arg-type]
                final_risk_score=rec.final_risk_score,
                amount_usd=rec.amount_usd,
                currency=rec.currency,
                account_id=rec.account_id,
                pillars=PillarBreakdown(
                    supervised_score=rec.supervised_score,
                    anomaly_score=rec.anomaly_score,
                    rule_score=rec.rule_score,
                    weights={"supervised": 0.55, "anomaly": 0.25, "rule": 0.20},
                    triggered_rules=triggered,
                    override_applied=rec.override_applied,
                    velocity_available=True,
                ),
                model_version=rec.model_version,
                latency_ms=rec.latency_ms,
                timestamp=rec.timestamp,
            )

    def get_transaction_record(self, transaction_id: str) -> TransactionRecord | None:
        with self._session_factory() as session:
            return session.get(TransactionRecord, transaction_id)

    def list_transactions(
        self,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[TransactionSummary], int]:
        with self._session_factory() as session:
            total = int(session.scalar(select(func.count()).select_from(TransactionRecord)) or 0)
            stmt = (
                select(TransactionRecord)
                .order_by(TransactionRecord.timestamp.desc())
                .offset(offset)
                .limit(limit)
            )
            rows = session.scalars(stmt).all()
            items = [
                TransactionSummary(
                    transaction_id=r.transaction_id,
                    timestamp=r.timestamp,
                    account_id=r.account_id,
                    amount_usd=r.amount_usd,
                    currency=r.currency,
                    decision=r.decision,  # type: ignore[arg-type]
                    final_risk_score=r.final_risk_score,
                    supervised_score=r.supervised_score,
                    anomaly_score=r.anomaly_score,
                    rule_score=r.rule_score,
                    model_version=r.model_version,
                )
                for r in rows
            ]
            return items, total
