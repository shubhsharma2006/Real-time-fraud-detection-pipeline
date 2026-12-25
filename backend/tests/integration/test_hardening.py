"""Regression & failure-injection tests for Alembic, Redis degradation, and DLQ replay."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from fraudshield.api.dependencies import build_container
from fraudshield.core.config import Settings
from fraudshield.main import create_app

ANALYST_HEADERS = {"X-API-Key": "dev-analyst-key-change-me"}
ADMIN_HEADERS = {"X-API-Key": "dev-admin-key-change-me"}


def _txn_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 18_000.0,
        "Amount": 110.0,
        "currency": "USD",
        "account_id": "acct_hard_1",
        "device_id": "dev_hard_1",
        **{f"V{i}": 0.0 for i in range(1, 29)},
    }
    data.update(overrides)
    return data


class _BrokenRedisCache:
    """Simulates a total Redis outage on every cache/stream operation."""

    def get_idempotent(self, key: str) -> str | None:
        raise ConnectionError("Redis unreachable")

    def set_idempotent(self, key: str, value: str, ttl_seconds: int = 86_400) -> None:
        raise ConnectionError("Redis unreachable")

    def increment_velocity(self, entity_key: str, window_seconds: int = 300) -> int:
        raise ConnectionError("Redis unreachable")

    def enqueue_audit(self, payload: dict[str, object]) -> str:
        raise ConnectionError("Redis unreachable")

    def read_audit_batch(self, count: int = 20) -> list[tuple[str, dict[str, object]]]:
        return []

    def ack_audit(self, msg_id: str) -> None:
        pass

    def push_dlq(self, msg_id: str, payload: dict[str, object], error: str) -> None:
        pass

    def dlq_size(self) -> int:
        raise ConnectionError("Redis unreachable")

    def read_dlq_batch(self, count: int = 50) -> list[tuple[str, dict[str, object]]]:
        return []

    def remove_dlq_entry(self, msg_id: str) -> None:
        pass


def test_alembic_migrations_create_all_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_test.db"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    expected = {
        "transactions",
        "fraud_rules",
        "rule_audit_log",
        "entity_blocklist",
        "model_registry",
        "dlq_replay_audit",
        "alembic_version",
    }
    assert expected.issubset(tables)


def test_redis_outage_graceful_degradation_preserves_idempotency_and_audit(tmp_path: Path) -> None:
    settings = Settings(LOCAL_MODE=True, LOCAL_DB_PATH=str(tmp_path / "degraded.db"))
    container = build_container(settings)
    broken = _BrokenRedisCache()
    container.cache_repo = broken  # type: ignore[assignment]
    container.hybrid_service.cache_repo = broken
    container.audit_worker = None

    app = create_app(settings=settings, container=container)
    with TestClient(app) as client:
        idem_key = f"degraded-idem-{uuid.uuid4()}"
        r1 = client.post("/api/v1/detect", json=_txn_payload(idempotency_key=idem_key), headers=ANALYST_HEADERS)
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["degraded"] is True
        assert b1["pillars"]["velocity_available"] is False
        assert "redis_velocity_unavailable" in b1["degraded_reasons"]
        assert "redis_audit_sync_fallback" in b1["degraded_reasons"]

        # Duplicate request during Redis outage still replays via DB fallback
        r2 = client.post("/api/v1/detect", json=_txn_payload(idempotency_key=idem_key), headers=ANALYST_HEADERS)
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["idempotent_replay"] is True
        assert b2["transaction_id"] == b1["transaction_id"]

        # Audit record was durably persisted synchronously
        txns = client.get("/api/v1/transactions", headers=ANALYST_HEADERS).json()
        assert txns["total"] == 1
        assert txns["items"][0]["transaction_id"] == b1["transaction_id"]

        # Metrics expose degraded counters (requires viewer+ auth)
        m = client.get("/metrics", headers=ANALYST_HEADERS).json()
        assert m["degraded_requests_total"] >= 1
        assert m["redis_errors_total"] >= 1


def test_controlled_dlq_replay_rbac_validation_and_audit(tmp_path: Path) -> None:
    settings = Settings(LOCAL_MODE=True, LOCAL_DB_PATH=str(tmp_path / "dlq_replay.db"))
    container = build_container(settings)
    valid_txn_id = str(uuid.uuid4())
    valid_payload = {
        "transaction_id": valid_txn_id,
        "idempotency_key": f"dlq-{valid_txn_id}",
        "idempotent_replay": False,
        "decision": "REVIEW",
        "final_risk_score": 0.45,
        "amount_usd": 250.0,
        "currency": "USD",
        "account_id": "acct_dlq",
        "device_id": "dev_dlq",
        "pillars": {
            "supervised_score": 0.4,
            "anomaly_score": 0.5,
            "rule_score": 0.0,
            "weights": {"supervised": 0.55, "anomaly": 0.25, "rule": 0.2},
            "triggered_rules": [],
            "override_applied": None,
            "velocity_available": True,
        },
        "model_version": "v1.0.0",
        "latency_ms": 12.5,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    container.cache_repo.push_dlq("dlq-valid-1", valid_payload, "db_timeout")
    container.cache_repo.push_dlq("dlq-bad-1", {"corrupt": True}, "json_schema_error")

    app = create_app(settings=settings, container=container)
    with TestClient(app) as client:
        # Analyst cannot inspect or replay DLQ
        assert client.get("/api/v1/admin/dlq", headers=ANALYST_HEADERS).status_code == 403
        assert client.post("/api/v1/admin/dlq/replay", headers=ANALYST_HEADERS).status_code == 403

        # Admin replays DLQ
        rep = client.post("/api/v1/admin/dlq/replay", headers=ADMIN_HEADERS)
        assert rep.status_code == 200
        body = rep.json()
        assert body["attempted"] == 2
        assert body["replayed"] == 1
        assert body["skipped_invalid"] == 1
        assert body["failed"] == 0
        assert body["remaining_dlq_size"] == 0

        # Valid transaction is now in DB
        txns = client.get("/api/v1/transactions", headers=ANALYST_HEADERS).json()
        assert any(t["transaction_id"] == valid_txn_id for t in txns["items"])

        # Replay audit log is recorded
        status_resp = client.get("/api/v1/admin/dlq", headers=ADMIN_HEADERS).json()
        assert status_resp["dlq_size"] == 0
        assert len(status_resp["recent_replays"]) == 1
        assert status_resp["recent_replays"][0]["replayed"] == 1
