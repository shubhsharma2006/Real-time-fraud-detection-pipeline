"""SQLAlchemy repository for cached per-transaction XAI explanations."""

from __future__ import annotations

from datetime import datetime, timezone
import json

from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.explanation import TransactionExplanationRecord
from fraudshield.models.transaction import TransactionRecord
from fraudshield.schemas.detection import TriggeredRuleDetail
from fraudshield.schemas.explanation import (
    AnomalyDriver,
    FeatureContribution,
    TransactionExplanationResponse,
)


class ExplanationRepository:
    """Caches and retrieves computed SHAP explanations."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def get_explanation(
        self,
        txn: TransactionRecord,
    ) -> TransactionExplanationResponse | None:
        with self._session_factory() as session:
            rec = session.get(TransactionExplanationRecord, txn.transaction_id)
            if rec is None:
                return None
            return TransactionExplanationResponse(
                transaction_id=rec.transaction_id,
                decision=txn.decision,  # type: ignore[arg-type]
                final_risk_score=txn.final_risk_score,
                base_value=rec.base_value,
                explainer_type=rec.explainer_type,  # type: ignore[arg-type]
                top_features=[FeatureContribution(**x) for x in json.loads(rec.top_features_json)],
                anomaly_drivers=[AnomalyDriver(**x) for x in json.loads(rec.anomaly_drivers_json)],
                reason_codes=json.loads(rec.reason_codes_json),
                triggered_rules=[
                    TriggeredRuleDetail(**x) for x in json.loads(txn.triggered_rules_json or "[]")
                ],
                model_version=rec.model_version,
                cached=True,
                latency_ms=0.0,
            )

    def save_explanation(self, exp: TransactionExplanationResponse) -> None:
        with self._session_factory() as session:
            if session.get(TransactionExplanationRecord, exp.transaction_id) is not None:
                return
            session.add(
                TransactionExplanationRecord(
                    transaction_id=exp.transaction_id,
                    base_value=exp.base_value,
                    explainer_type=exp.explainer_type,
                    top_features_json=json.dumps([f.model_dump() for f in exp.top_features]),
                    anomaly_drivers_json=json.dumps([a.model_dump() for a in exp.anomaly_drivers]),
                    reason_codes_json=json.dumps(exp.reason_codes),
                    model_version=exp.model_version,
                    created_at=datetime.now(timezone.utc),
                )
            )
            session.commit()
