"""Strict transaction input schemas with currency and finite-float validation."""

from __future__ import annotations

from datetime import datetime
import math
from typing import Literal

from pydantic import BaseModel, Field, field_validator

SUPPORTED_CURRENCIES = {"USD", "EUR", "GBP", "INR", "CAD", "AUD"}


class TransactionRequest(BaseModel):
    """Incoming transaction payload for real-time hybrid fraud evaluation."""

    idempotency_key: str | None = Field(default=None, max_length=128)
    Time: float = Field(ge=0.0)
    Amount: float = Field(gt=0.0, le=10_000_000.0)
    currency: str = Field(default="USD", min_length=3, max_length=3)

    # Enterprise entity & customer context
    account_id: str = Field(default="acct_anonymous", max_length=128)
    device_id: str = Field(default="dev_unknown", max_length=128)
    payment_method: str = Field(default="card", max_length=64)
    merchant_id: str = Field(default="merch_unknown", max_length=128)
    ip_address: str = Field(default="0.0.0.0", max_length=64)
    customer_tier: Literal["standard", "premium", "enterprise"] = "standard"

    # Enterprise v2 Device, IP & Session ATO signals + Dynamic 3DS step-up
    geo_country: str = Field(default="US", min_length=2, max_length=8)
    is_vpn_or_proxy: bool = False
    device_age_hours: float = Field(default=720.0, ge=0.0, le=100_000.0)
    impossible_travel_kmh: float = Field(default=0.0, ge=0.0, le=50_000.0)
    step_up_enabled: bool = False

    # PCA features V1..V28
    V1: float
    V2: float
    V3: float
    V4: float
    V5: float
    V6: float
    V7: float
    V8: float
    V9: float
    V10: float
    V11: float
    V12: float
    V13: float
    V14: float
    V15: float
    V16: float
    V17: float
    V18: float
    V19: float
    V20: float
    V21: float
    V22: float
    V23: float
    V24: float
    V25: float
    V26: float
    V27: float
    V28: float

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, v: str) -> str:
        code = v.upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{v}'. Supported: {sorted(SUPPORTED_CURRENCIES)}")
        return code

    @field_validator("Time", "Amount", *(f"V{i}" for i in range(1, 29)))
    @classmethod
    def validate_finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("Numeric feature must be finite (not NaN or Inf).")
        return v


class BatchDetectionRequest(BaseModel):
    """Batch scoring request (max 100 transactions per call)."""

    transactions: list[TransactionRequest] = Field(min_length=1, max_length=100)


class RawPaymentRequest(BaseModel):
    """Production raw-payment contract (ML-02 & ML-09) without PCA V1..V28."""

    idempotency_key: str | None = Field(default=None, max_length=128)
    timestamp_utc: datetime
    Amount: float = Field(gt=0.0, le=10_000_000.0)
    currency: str = Field(default="USD", min_length=3, max_length=3)

    account_id: str = Field(default="acct_anonymous", max_length=128)
    device_id: str = Field(default="dev_unknown", max_length=128)
    payment_method: str = Field(default="card", max_length=64)
    merchant_id: str = Field(default="merch_unknown", max_length=128)
    ip_address: str = Field(default="0.0.0.0", max_length=64)
    customer_tier: Literal["standard", "premium", "enterprise"] = "standard"

    # Enterprise v2 Device, IP & Session ATO signals + Dynamic 3DS step-up
    geo_country: str = Field(default="US", min_length=2, max_length=8)
    is_vpn_or_proxy: bool = False
    device_age_hours: float = Field(default=720.0, ge=0.0, le=100_000.0)
    impossible_travel_kmh: float = Field(default=0.0, ge=0.0, le=50_000.0)
    step_up_enabled: bool = False

    @field_validator("currency")
    @classmethod
    def validate_raw_currency(cls, v: str) -> str:
        code = v.upper()
        if code not in SUPPORTED_CURRENCIES:
            raise ValueError(f"Unsupported currency '{v}'. Supported: {sorted(SUPPORTED_CURRENCIES)}")
        return code

    @field_validator("Amount")
    @classmethod
    def validate_raw_amount_finite(cls, v: float) -> float:
        if not math.isfinite(v):
            raise ValueError("Amount must be finite (not NaN or Inf).")
        return v
