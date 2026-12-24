"""Unit tests for RuleEngineService and HybridDetectionService."""

from __future__ import annotations

from pathlib import Path

import pytest

from fraudshield.core.exceptions import ArtifactIntegrityError, ValidationDomainError
from fraudshield.schemas.rule import BlocklistCreate, RuleCreate
from fraudshield.schemas.transaction import TransactionRequest
from fraudshield.services.anomaly_service import AnomalyDetectionService
from fraudshield.services.feature_service import FeatureEngineeringService
from fraudshield.services.hybrid_service import HybridDetectionService
from fraudshield.services.rule_service import RuleEngineService
from fraudshield.services.supervised_service import SupervisedMLService, verify_checksum


def _sample_txn(**overrides: object) -> TransactionRequest:
    base: dict[str, object] = {
        "Time": 40_000.0,
        "Amount": 75.0,
        "currency": "USD",
        "account_id": "acct_100",
        "device_id": "dev_100",
        **{f"V{i}": 0.0 for i in range(1, 29)},
    }
    base.update(overrides)
    return TransactionRequest(**base)


def test_rule_engine_currency_aware_and_no_auto_block_at_25k() -> None:
    svc = RuleEngineService()
    # 30,000 USD should trigger extreme amount REVIEW escalation, NOT FORCE_BLOCK
    txn = _sample_txn(Amount=30_000.0, currency="USD")
    res = svc.evaluate(txn, amount_usd=30_000.0, velocity_count=1)
    assert res.override_decision == "REVIEW"
    assert any(r.rule_id == "RULE_EXTREME_AMOUNT_REVIEW" for r in res.triggered_rules)


def test_rule_engine_blocklist_cannot_be_bypassed_by_force_approve() -> None:
    svc = RuleEngineService()
    svc.create_rule(
        RuleCreate(
            rule_id="RULE_VIP_ALLOW",
            name="VIP Allowlist",
            condition_type="AMOUNT_USD_GT",
            threshold=1.0,
            risk_weight=0.0,
            action="FORCE_APPROVE",
            allow_override=True,
            priority=5,
        ),
        actor="admin",
    )
    svc.add_blocklist(
        BlocklistCreate(entity_type="account_id", entity_value="acct_bad", reason="Confirmed fraud"),
        actor="admin",
    )
    txn = _sample_txn(account_id="acct_bad", Amount=100.0)
    res = svc.evaluate(txn, amount_usd=100.0)
    assert res.override_decision == "BLOCK"
    assert res.override_rule_id == "RULE_BLOCKLIST_ENTITY"


def test_rule_engine_requires_allow_override_for_hard_actions() -> None:
    svc = RuleEngineService()
    with pytest.raises(ValidationDomainError):
        svc.create_rule(
            RuleCreate(
                rule_id="RULE_UNSAFE",
                name="Unsafe Rule",
                condition_type="AMOUNT_USD_GT",
                threshold=100.0,
                action="FORCE_BLOCK",
                allow_override=False,
            ),
            actor="admin",
        )


def test_verify_checksum_raises_on_tampered_artifact(tmp_path: Path) -> None:
    f = tmp_path / "model.joblib"
    f.write_bytes(b"corrupted-bytes")
    with pytest.raises(ArtifactIntegrityError):
        verify_checksum(f, "0" * 64)


def test_hybrid_service_end_to_end_scoring_and_idempotency() -> None:
    artifacts_dir = Path("artifacts")
    version = "v1.0.0"
    hybrid = HybridDetectionService(
        artifacts_dir=artifacts_dir,
        model_version=version,
        feature_service=FeatureEngineeringService(artifacts_dir, version),
        supervised_service=SupervisedMLService(artifacts_dir, version, verify_integrity=True),
        anomaly_service=AnomalyDetectionService(artifacts_dir, version, verify_integrity=True),
        rule_service=RuleEngineService(),
    )

    txn = _sample_txn(idempotency_key="idem-001", Amount=50.0)
    r1 = hybrid.evaluate(txn)
    r2 = hybrid.evaluate(txn)

    assert r1.idempotent_replay is False
    assert r2.idempotent_replay is True
    assert r1.transaction_id == r2.transaction_id
    assert 0.0 <= r1.final_risk_score <= 1.0
    assert r1.decision in ("APPROVE", "REVIEW", "BLOCK")
