"""Integration & failure tests for Component 2: Alerts, Transactional Outbox, and SSE Replay."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import time
import uuid

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from fraudshield.api.dependencies import build_container
from fraudshield.core.config import Settings
from fraudshield.main import create_app


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _txn_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 7200.0,
        "Amount": 6500.0,  # triggers HIGH_RISK / rule boost
        "currency": "USD",
        "account_id": "acct_c2_1",
        "device_id": "dev_c2_shared",
        "ip_address": "10.10.10.10",
        "V1": -2.4,
        "V2": 2.1,
        "V4": 2.8,
        "V11": 2.2,
        "V14": -3.0,
        "V17": -2.5,
        **{f"V{i}": 0.0 for i in range(1, 29) if i not in (1, 2, 4, 11, 14, 17)},
    }
    data.update(overrides)
    return data


def test_alembic_0004_creates_alert_and_outbox_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "c2_alembic.db"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert {"alerts", "event_outbox", "alert_config"}.issubset(tables)


def test_alert_generation_fanout_dedup_and_atomic_ack(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "c2_alerts.db")))
    with TestClient(app) as client:
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        admin_h = _login(client, "admin", "Admin@FraudShield1")

        # 3 distinct accounts sharing dev_c2_shared -> triggers SUSPICIOUS_DEVICE_IP + HIGH_RISK_TRANSACTION
        idem = f"c2-idem-{uuid.uuid4()}"
        for idx in range(3):
            res = client.post(
                "/api/v1/detect",
                json=_txn_payload(
                    account_id=f"acct_ring_{idx}",
                    idempotency_key=idem if idx == 2 else None,
                ),
                headers=analyst_h,
            )
            assert res.status_code == 200

        # Idempotent replay on 3rd txn must NOT create duplicate alerts
        dup = client.post(
            "/api/v1/detect",
            json=_txn_payload(account_id="acct_ring_2", idempotency_key=idem),
            headers=analyst_h,
        )
        assert dup.status_code == 200
        assert dup.json()["idempotent_replay"] is True

        # Wait briefly for async AuditWorker to process queued alerts
        time.sleep(0.4)

        alerts_resp = client.get("/api/v1/alerts", headers=viewer_h).json()
        assert alerts_resp["total"] >= 4
        types = {a["alert_type"] for a in alerts_resp["items"]}
        assert "HIGH_RISK_TRANSACTION" in types
        assert "SUSPICIOUS_DEVICE_IP" in types

        target_id = alerts_resp["items"][0]["alert_id"]

        # Viewer cannot acknowledge -> 403
        assert client.post(f"/api/v1/alerts/{target_id}/ack", headers=viewer_h).status_code == 403

        # Analyst acknowledges -> 200
        ack1 = client.post(f"/api/v1/alerts/{target_id}/ack", headers=analyst_h)
        assert ack1.status_code == 200
        assert ack1.json()["status"] == "ACKNOWLEDGED"

        # Second ack by admin conflicts -> 409
        ack2 = client.post(f"/api/v1/alerts/{target_id}/ack", headers=admin_h)
        assert ack2.status_code == 409

        # Resolve -> 200
        res_ok = client.post(f"/api/v1/alerts/{target_id}/resolve", headers=admin_h)
        assert res_ok.status_code == 200
        assert res_ok.json()["status"] == "RESOLVED"


def test_transactional_outbox_recovers_after_redis_outage(tmp_path: Path) -> None:
    settings = Settings(LOCAL_DB_PATH=str(tmp_path / "c2_outbox.db"))
    container = build_container(settings)
    real_cache = container.cache_repo

    class _FailingLiveBus:
        def __getattr__(self, name: str):
            if name in ("publish_live_event", "increment_velocity", "get_idempotent", "set_idempotent", "enqueue_audit", "track_entity_fanout"):
                raise ConnectionError("Redis down")
            return getattr(real_cache, name)

    # Simulate Redis outage during /detect
    container.cache_repo = _FailingLiveBus()  # type: ignore[assignment]
    container.hybrid_service.cache_repo = container.cache_repo
    container.alert_service.cache_repo = container.cache_repo
    container.outbox_publisher.cache_repo = container.cache_repo
    container.audit_worker = None

    app = create_app(settings=settings, container=container)
    with TestClient(app) as client:
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        r = client.post("/api/v1/detect", json=_txn_payload(), headers=analyst_h)
        assert r.status_code == 200
        assert r.json()["degraded"] is True

        # Outbox still has PENDING rows; nothing was lost
        pending = container.alert_repo.fetch_pending_outbox(limit=20)
        assert len(pending) >= 2

        # Restore Redis and run outbox publisher
        container.cache_repo = real_cache
        container.outbox_publisher.cache_repo = real_cache
        published = container.outbox_publisher.publish_pending_once(batch_size=20)
        assert published >= 2
        assert len(container.alert_repo.fetch_pending_outbox(limit=20)) == 0


def test_sse_stream_auth_and_last_event_id_replay(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "c2_sse.db")))
    with TestClient(app) as client:
        # Unauthenticated SSE -> 401
        assert client.get("/api/v1/stream/events?max_events=1").status_code == 401

        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")

        # Generate 2 scored transactions (produces >= 4 outbox events)
        client.post("/api/v1/detect", json=_txn_payload(account_id="sse_1"), headers=analyst_h)
        client.post("/api/v1/detect", json=_txn_payload(account_id="sse_2"), headers=analyst_h)
        time.sleep(0.4)

        # Read first 2 events via SSE
        r1 = client.get("/api/v1/stream/events?max_events=2", headers=viewer_h)
        assert r1.status_code == 200
        assert "id: 1" in r1.text
        assert "event: " in r1.text

        # Reconnect with Last-Event-ID: 2 -> must replay from seq_id 3 onward without skipping
        r2 = client.get(
            "/api/v1/stream/events?max_events=2",
            headers={**viewer_h, "Last-Event-ID": "2"},
        )
        assert r2.status_code == 200
        assert "id: 3" in r2.text
        assert "id: 1\n" not in r2.text


def test_redis_tail_cursor_handles_over_500_events_without_stalling() -> None:
    import json
    from fraudshield.repositories.cache_repo import RedisCacheRepository

    class _FakeRedisClient:
        def xgroup_create(self, *args, **kwargs):
            pass

        def register_script(self, *args, **kwargs):
            return lambda *a, **kw: 1

        def xrevrange(self, key, max="+", min="-", count=500):
            # Simulate 600 items in stream; XREVRANGE returns newest 500 (600 down to 101)
            return [
                (
                    f"{seq}-0",
                    {
                        "seq_id": str(seq),
                        "event_id": f"e-{seq}",
                        "event_type": "transaction_scored",
                        "payload": json.dumps({"seq_id": seq}),
                    },
                )
                for seq in range(600, 100, -1)
            ]

    repo = RedisCacheRepository.__new__(RedisCacheRepository)
    repo.client = _FakeRedisClient()  # type: ignore[assignment]

    events, trimmed = repo.read_live_events(after_seq_id=595, count=50)
    assert trimmed is False
    assert [e["seq_id"] for e in events] == [596, 597, 598, 599, 600]

    old_events, old_trimmed = repo.read_live_events(after_seq_id=10, count=50)
    assert old_events == []
    assert old_trimmed is True


def test_outbox_max_attempts_dead_letters_poison_row(tmp_path: Path) -> None:
    from sqlalchemy import select
    from fraudshield.models.alert import EventOutboxRecord
    from fraudshield.models.base import build_engine, init_db
    from fraudshield.repositories.alert_repo import AlertRepository
    from fraudshield.repositories.cache_repo import InMemoryCacheRepository
    from fraudshield.workers.outbox_publisher import OutboxPublisher

    cfg = Settings(LOCAL_MODE=True, LOCAL_DB_PATH=str(tmp_path / "outbox_max.db"))
    sf = init_db(build_engine(cfg))
    alert_repo = AlertRepository(sf)
    cache = InMemoryCacheRepository()

    # Insert one row via atomic save
    alert_repo.save_transaction_and_alerts_atomic({"transaction_id": "t-poison"}, [])

    class _AlwaysFailBus(InMemoryCacheRepository):
        def publish_live_event(self, seq_id: int, event_id: str, event_type: str, payload: dict[str, object]) -> None:
            raise ConnectionError("Simulated Redis failure")

    pub = OutboxPublisher(alert_repo=alert_repo, cache_repo=_AlwaysFailBus(), max_attempts=3)
    for _ in range(3):
        pub.publish_pending_once()

    with sf() as session:
        row = session.scalars(select(EventOutboxRecord)).first()
        assert row is not None
        assert row.status == "FAILED"
        assert row.attempt_count == 3

    # Subsequent valid event publishes normally without being blocked
    pub.cache_repo = cache
    alert_repo.save_transaction_and_alerts_atomic({"transaction_id": "t-good"}, [])
    assert pub.publish_pending_once() == 1


def test_alert_burst_grouping_safeguards_and_trusted_ip_allowlist(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "c2_group.db")))
    with TestClient(app) as client:
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")

        # 5 rapid high-risk txns on SAME account_id + trusted IP 127.0.0.1
        txn_ids = []
        for idx in range(5):
            r = client.post(
                "/api/v1/detect",
                json=_txn_payload(
                    account_id="acct_burst_group",
                    device_id=f"dev_u_{idx}",
                    ip_address="127.0.0.1",
                ),
                headers=analyst_h,
            )
            assert r.status_code == 200
            txn_ids.append(r.json()["transaction_id"])

        time.sleep(0.5)
        alerts = client.get("/api/v1/alerts?alert_type=HIGH_RISK_TRANSACTION", headers=viewer_h).json()
        assert alerts["total"] == 1
        grouped = alerts["items"][0]
        assert grouped["occurrence_count"] == 5
        assert grouped["first_seen_at"] <= grouped["last_seen_at"]
        assert len(grouped["metadata"]["transaction_ids"]) == 5
        for tid in txn_ids:
            assert tid in grouped["metadata"]["transaction_ids"]

        # Trusted IP 127.0.0.1 should NOT trigger SUSPICIOUS_DEVICE_IP
        dev_ip_alerts = client.get("/api/v1/alerts?alert_type=SUSPICIOUS_DEVICE_IP", headers=viewer_h).json()
        assert dev_ip_alerts["total"] == 0

        # Acknowledge the grouped alert -> next txn must create a NEW OPEN alert
        assert client.post(f"/api/v1/alerts/{grouped['alert_id']}/ack", headers=analyst_h).status_code == 200
        client.post(
            "/api/v1/detect",
            json=_txn_payload(account_id="acct_burst_group", device_id="dev_u_9", ip_address="127.0.0.1"),
            headers=analyst_h,
        )
        time.sleep(0.4)
        after = client.get("/api/v1/alerts?alert_type=HIGH_RISK_TRANSACTION", headers=viewer_h).json()
        assert after["total"] == 2
        statuses = {a["status"] for a in after["items"]}
        assert statuses == {"OPEN", "ACKNOWLEDGED"}


def test_sse_broadcaster_enforces_max_connections(tmp_path: Path) -> None:
    import pytest
    from fraudshield.services.sse_broadcaster import SSECapacityError

    settings = Settings(LOCAL_DB_PATH=str(tmp_path / "c2_cap.db"), MAX_SSE_CONNECTIONS=1)
    container = build_container(settings)
    q1 = container.sse_broadcaster.subscribe()
    try:
        with pytest.raises(SSECapacityError):
            container.sse_broadcaster.subscribe()
    finally:
        container.sse_broadcaster.unsubscribe(q1)
