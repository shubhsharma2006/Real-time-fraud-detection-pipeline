"""Unit tests for Phase 3 repositories, TTL/velocity cache, and AuditWorker DLQ."""

from __future__ import annotations

from pathlib import Path
import time

from fraudshield.core.config import Settings
from fraudshield.models.base import build_engine, init_db
from fraudshield.repositories.cache_repo import InMemoryCacheRepository
from fraudshield.repositories.rule_repo import RuleRepository
from fraudshield.repositories.transaction_repo import TransactionRepository
from fraudshield.schemas.rule import RuleCreate
from fraudshield.schemas.transaction import TransactionRequest
from fraudshield.services.anomaly_service import AnomalyDetectionService
from fraudshield.services.feature_service import FeatureEngineeringService
from fraudshield.services.hybrid_service import HybridDetectionService
from fraudshield.services.rule_service import RuleEngineService
from fraudshield.services.supervised_service import SupervisedMLService
from fraudshield.workers.audit_worker import AuditWorker


def test_in_memory_cache_ttl_and_velocity() -> None:
    cache = InMemoryCacheRepository(default_ttl=1, default_window=5)
    cache.set_idempotent("k1", '{"ok": true}', ttl_seconds=1)
    assert cache.get_idempotent("k1") == '{"ok": true}'
    time.sleep(1.05)
    assert cache.get_idempotent("k1") is None

    counts = [cache.increment_velocity("acct:u1", window_seconds=5) for _ in range(6)]
    assert counts == [1, 2, 3, 4, 5, 6]


def test_sqlite_rule_and_transaction_persistence(tmp_path: Path) -> None:
    cfg = Settings(LOCAL_MODE=True, LOCAL_DB_PATH=str(tmp_path / "persist.db"))
    engine = build_engine(cfg)
    sf = init_db(engine)

    rule_repo = RuleRepository(sf)
    rule_svc = RuleEngineService(rule_repo=rule_repo)
    rule_svc.create_rule(
        RuleCreate(
            rule_id="RULE_PERSIST_1",
            name="Persisted Rule",
            condition_type="AMOUNT_USD_GT",
            threshold=999.0,
            risk_weight=0.25,
        ),
        actor="admin-test",
    )

    # Re-instantiate from DB to confirm persistence
    rule_svc_reloaded = RuleEngineService(rule_repo=rule_repo)
    assert any(r.rule_id == "RULE_PERSIST_1" for r in rule_svc_reloaded.list_rules())
    assert len(rule_svc_reloaded.list_audit_log()) >= 1


def test_audit_worker_retries_and_routes_to_dlq(tmp_path: Path) -> None:
    cache = InMemoryCacheRepository()
    cache.enqueue_audit({"bad": "payload-missing-fields"})

    cfg = Settings(LOCAL_MODE=True, LOCAL_DB_PATH=str(tmp_path / "dlq.db"))
    sf = init_db(build_engine(cfg))
    txn_repo = TransactionRepository(sf)

    worker = AuditWorker(cache_repo=cache, transaction_repo=txn_repo, max_retries=2, base_backoff_sec=0.01)
    processed = worker.process_once()

    assert processed == 1
    assert cache.dlq_size() == 1


def test_hybrid_velocity_spike_and_worker_drain(tmp_path: Path) -> None:
    cfg = Settings(LOCAL_MODE=True, LOCAL_DB_PATH=str(tmp_path / "e2e.db"))
    sf = init_db(build_engine(cfg))
    txn_repo = TransactionRepository(sf)
    cache = InMemoryCacheRepository()

    hybrid = HybridDetectionService(
        artifacts_dir=Path("artifacts"),
        model_version="v1.0.0",
        feature_service=FeatureEngineeringService(Path("artifacts"), "v1.0.0"),
        supervised_service=SupervisedMLService(Path("artifacts"), "v1.0.0"),
        anomaly_service=AnomalyDetectionService(Path("artifacts"), "v1.0.0"),
        rule_service=RuleEngineService(),
        cache_repo=cache,
        transaction_repo=txn_repo,
    )
    worker = AuditWorker(cache_repo=cache, transaction_repo=txn_repo)

    # Send 6 rapid transactions for same account -> 6th should trigger RULE_VELOCITY_SPIKE
    last_resp = None
    for idx in range(6):
        txn = TransactionRequest(
            Time=1000.0 + idx,
            Amount=50.0,
            account_id="acct_burst",
            device_id="dev_burst",
            **{f"V{i}": 0.0 for i in range(1, 29)},
        )
        last_resp = hybrid.evaluate(txn)

    assert last_resp is not None
    assert any(r.rule_id == "RULE_VELOCITY_SPIKE" for r in last_resp.pillars.triggered_rules)

    drained = worker.process_once(batch_size=20)
    assert drained == 6
    assert cache.dlq_size() == 0

    rows, total = txn_repo.list_transactions(limit=10, offset=0)
    assert total == 6
    assert len(rows) == 6
