"""ORM models for Enterprise v2: Shadow Mode, 3DS Challenges, and Chargebacks."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from fraudshield.models.base import Base


class ShadowPredictionRecord(Base):
    __tablename__ = "shadow_predictions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    transaction_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    champion_version: Mapped[str] = mapped_column(String(64), nullable=False)
    shadow_version: Mapped[str] = mapped_column(String(64), nullable=False)
    champion_score: Mapped[float] = mapped_column(Float, nullable=False)
    champion_decision: Mapped[str] = mapped_column(String(16), nullable=False)
    shadow_score: Mapped[float] = mapped_column(Float, nullable=False)
    shadow_decision: Mapped[str] = mapped_column(String(16), nullable=False)
    latency_ms: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )


class ChallengeVerificationRecord(Base):
    __tablename__ = "challenge_verifications"

    challenge_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    account_id: Mapped[str] = mapped_column(String(128), nullable=False)
    method: Mapped[str] = mapped_column(String(24), nullable=False, default="3DS2")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="PENDING")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChargebackEventRecord(Base):
    __tablename__ = "chargeback_events"

    chargeback_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    amount_usd: Mapped[float] = mapped_column(Float, nullable=False)
    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    case_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
