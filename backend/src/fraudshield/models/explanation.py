"""ORM model for persisted per-transaction SHAP & rule explanations."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from fraudshield.models.base import Base


class TransactionExplanationRecord(Base):
    __tablename__ = "transaction_explanations"

    transaction_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    base_value: Mapped[float] = mapped_column(Float)
    explainer_type: Mapped[str] = mapped_column(String(32))
    top_features_json: Mapped[str] = mapped_column(Text, default="[]")
    anomaly_drivers_json: Mapped[str] = mapped_column(Text, default="[]")
    reason_codes_json: Mapped[str] = mapped_column(Text, default="[]")
    model_version: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
    )
