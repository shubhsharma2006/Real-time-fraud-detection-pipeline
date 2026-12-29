"""Integration tests for Component 4: Graph-Based Fraud Detection & Prometheus metrics."""

from __future__ import annotations

from pathlib import Path
import sqlite3

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from fraudshield.core.config import Settings
from fraudshield.main import create_app


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _txn_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 43200.0,
        "Amount": 120.0,
        "currency": "USD",
        "account_id": "acct_g_1",
        "device_id": "dev_g_shared",
        "ip_address": "198.51.100.10",
        "merchant_id": "merch_g_1",
        "payment_method": "card",
        **{f"V{i}": 0.0 for i in range(1, 29)},
    }
    data.update(overrides)
    return data


def test_alembic_0007_creates_entity_edges_table(tmp_path: Path) -> None:
    db_path = tmp_path / "c4_alembic.db"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    assert "entity_edges" in tables


def test_graph_fraud_ring_detection_allowlist_and_prometheus(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(
            LOCAL_DB_PATH=str(tmp_path / "c4_graph.db"),
            TRUSTED_SHARED_IPS=["127.0.0.1"],
        )
    )
    with TestClient(app) as client:
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        admin_h = _login(client, "admin", "Admin@FraudShield1")
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")

        # 0. Force-block amounts > $5,000 so r1 deterministically produces BLOCK
        rule_resp = client.post(
            "/api/v1/rules",
            json={
                "rule_id": "R_GRAPH_BLOCK_HIGH_AMT",
                "name": "Block high amount for graph ring test",
                "description": "Triggers BLOCK for graph test",
                "condition_type": "AMOUNT_USD_GT",
                "threshold": 5000.0,
                "action": "FORCE_BLOCK",
                "risk_weight": 1.0,
                "priority": 1,
                "enabled": True,
                "allow_override": True,
            },
            headers=admin_h,
        )
        assert rule_resp.status_code == 201, rule_resp.text

        # 1. Score a BLOCK transaction on acct_g_1 using dev_g_shared
        r1 = client.post(
            "/api/v1/detect",
            json=_txn_payload(
                account_id="acct_g_1",
                device_id="dev_g_shared",
                ip_address="198.51.100.10",
                Amount=8000.0,
            ),
            headers=analyst_h,
        )
        assert r1.status_code == 200
        assert r1.json()["decision"] == "BLOCK"

        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.process_once()

        # 2. Score a clean-looking txn from acct_g_2 sharing dev_g_shared -> ring detected!
        r2 = client.post(
            "/api/v1/detect",
            json=_txn_payload(
                account_id="acct_g_2",
                device_id="dev_g_shared",
                ip_address="203.0.113.55",
            ),
            headers=analyst_h,
        )
        assert r2.status_code == 200
        body2 = r2.json()
        assert body2["pillars"]["graph_ring_detected"] is True
        assert body2["pillars"]["graph_score"] >= 0.70
        assert body2["final_risk_score"] >= 0.70

        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.process_once()

        # 3. Query /api/v1/graph/rings and /api/v1/graph/entity/device/dev_g_shared
        rings = client.get("/api/v1/graph/rings", headers=viewer_h)
        assert rings.status_code == 200
        ring_list = rings.json()
        assert any(r["hub_id"] == "dev_g_shared" and r["fraud_count"] >= 1 for r in ring_list)

        eg = client.get("/api/v1/graph/entity/device/dev_g_shared", headers=viewer_h)
        assert eg.status_code == 200
        eg_body = eg.json()
        assert eg_body["ring_detected"] is True
        assert eg_body["connected_fraud_count"] >= 1
        assert len(eg_body["nodes"]) >= 3

        # 4. Trusted shared IP (127.0.0.1) must not trigger false-positive ring
        for idx in (1, 2):
            client.post(
                "/api/v1/detect",
                json=_txn_payload(
                    account_id=f"acct_safe_{idx}",
                    device_id=f"dev_safe_{idx}",
                    ip_address="127.0.0.1",
                ),
                headers=analyst_h,
            )
        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.process_once()
        rings_after = client.get("/api/v1/graph/rings", headers=viewer_h).json()
        assert not any(r["hub_id"] == "127.0.0.1" for r in rings_after)

        # 5. Prometheus metrics endpoint
        prom = client.get("/metrics/prometheus", headers=viewer_h)
        assert prom.status_code == 200
        assert "fraudshield_requests_total" in prom.text
        assert 'fraudshield_decisions_total{decision="BLOCK"}' in prom.text
