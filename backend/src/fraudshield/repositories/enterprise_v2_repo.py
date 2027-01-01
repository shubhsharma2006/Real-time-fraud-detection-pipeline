"""Repository for Enterprise v2: Shadow Mode, 3DS Challenges, and Chargeback Ingestion."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.enterprise_v2 import (
    ChallengeVerificationRecord,
    ChargebackEventRecord,
    ShadowPredictionRecord,
)
from fraudshield.repositories.case_repo import CaseRepository
from fraudshield.schemas.case import CaseCreate


class ChallengeNotFoundError(Exception):
    pass


class EnterpriseV2Repository:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        case_repo: CaseRepository | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._case_repo = case_repo

    def record_shadow_prediction(
        self,
        *,
        transaction_id: str,
        champion_version: str,
        shadow_version: str,
        champion_score: float,
        champion_decision: str,
        shadow_score: float,
        shadow_decision: str,
        latency_ms: float,
    ) -> None:
        with self._session_factory() as session:
            session.add(
                ShadowPredictionRecord(
                    transaction_id=transaction_id,
                    champion_version=champion_version,
                    shadow_version=shadow_version,
                    champion_score=champion_score,
                    champion_decision=champion_decision,
                    shadow_score=shadow_score,
                    shadow_decision=shadow_decision,
                    latency_ms=latency_ms,
                    created_at=datetime.now(timezone.utc),
                )
            )
            session.commit()

    def get_shadow_report(self, limit: int = 200) -> dict[str, Any]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ShadowPredictionRecord)
                .order_by(desc(ShadowPredictionRecord.created_at))
                .limit(limit)
            ).all()
        if not rows:
            return {
                "total": 0,
                "agreement_rate": 0.0,
                "avg_score_delta": 0.0,
                "shadow_block_rate": 0.0,
                "champion_block_rate": 0.0,
                "recent": [],
            }
        agree = sum(1 for r in rows if r.champion_decision == r.shadow_decision)
        avg_delta = sum(abs(r.shadow_score - r.champion_score) for r in rows) / len(rows)
        shad_blk = sum(1 for r in rows if r.shadow_decision == "BLOCK") / len(rows)
        champ_blk = sum(1 for r in rows if r.champion_decision == "BLOCK") / len(rows)
        return {
            "total": len(rows),
            "agreement_rate": round(agree / len(rows), 4),
            "avg_score_delta": round(avg_delta, 5),
            "shadow_block_rate": round(shad_blk, 4),
            "champion_block_rate": round(champ_blk, 4),
            "recent": [
                {
                    "transaction_id": r.transaction_id,
                    "champion_version": r.champion_version,
                    "shadow_version": r.shadow_version,
                    "champion_score": r.champion_score,
                    "shadow_score": r.shadow_score,
                    "champion_decision": r.champion_decision,
                    "shadow_decision": r.shadow_decision,
                }
                for r in rows[:10]
            ],
        }

    def create_challenge(
        self, transaction_id: str, account_id: str, method: str = "3DS2"
    ) -> str:
        challenge_id = f"chl_{uuid.uuid4().hex[:12]}"
        with self._session_factory() as session:
            session.add(
                ChallengeVerificationRecord(
                    challenge_id=challenge_id,
                    transaction_id=transaction_id,
                    account_id=account_id,
                    method=method,
                    status="PENDING",
                    created_at=datetime.now(timezone.utc),
                )
            )
            session.commit()
        return challenge_id

    def verify_challenge(self, challenge_id: str, passed: bool) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            rec = session.get(ChallengeVerificationRecord, challenge_id)
            if rec is None:
                raise ChallengeNotFoundError(f"Challenge '{challenge_id}' not found.")
            rec.status = "PASSED" if passed else "FAILED"
            rec.verified_at = now
            session.commit()
            return {
                "challenge_id": rec.challenge_id,
                "transaction_id": rec.transaction_id,
                "account_id": rec.account_id,
                "method": rec.method,
                "status": rec.status,
                "final_decision": "APPROVE" if passed else "BLOCK",
                "verified_at": now.isoformat(),
            }

    def record_chargeback(
        self,
        *,
        transaction_id: str,
        reason_code: str,
        amount_usd: float,
        account_id: str = "acct_chargeback",
        actor: str = "webhook",
    ) -> dict[str, Any]:
        with self._session_factory() as session:
            existing = session.scalar(
                select(ChargebackEventRecord).where(
                    ChargebackEventRecord.transaction_id == transaction_id
                )
            )
            if existing is not None:
                return {
                    "chargeback_id": existing.chargeback_id,
                    "transaction_id": existing.transaction_id,
                    "reason_code": existing.reason_code,
                    "amount_usd": existing.amount_usd,
                    "case_id": existing.case_id,
                    "duplicate": True,
                }

        case_id: str | None = None
        if self._case_repo is not None:
            created = self._case_repo.create_case(
                CaseCreate(
                    title=f"Chargeback {reason_code} ({transaction_id[:12]})",
                    account_id=account_id,
                    priority="HIGH",
                    summary=f"Auto-created from chargeback webhook (${amount_usd:,.2f} USD).",
                    transaction_ids=[transaction_id],
                ),
                actor=actor,
            )
            closed = self._case_repo.close_case(
                created.case_id,
                disposition="CONFIRMED_FRAUD",
                summary=None,
                actor=actor,
            )
            case_id = closed.case_id

        cb_id = f"cb_{uuid.uuid4().hex[:12]}"
        with self._session_factory() as session:
            session.add(
                ChargebackEventRecord(
                    chargeback_id=cb_id,
                    transaction_id=transaction_id,
                    reason_code=reason_code,
                    amount_usd=amount_usd,
                    reported_at=datetime.now(timezone.utc),
                    case_id=case_id,
                )
            )
            session.commit()

        return {
            "chargeback_id": cb_id,
            "transaction_id": transaction_id,
            "reason_code": reason_code,
            "amount_usd": amount_usd,
            "case_id": case_id,
            "duplicate": False,
        }
