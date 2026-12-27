"""Unit and integration tests for Component 3: Explainable AI (TreeSHAP + Anomaly + Rules)."""

from __future__ import annotations

from pathlib import Path
import sqlite3
import time

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from fraudshield.core.config import Settings
from fraudshield.main import create_app


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _known_fraud_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 7200.0,
        "Amount": 6500.0,
        "currency": "USD",
        "account_id": "acct_xai_1",
        "device_id": "dev_xai_1",
        "V1": -2.4,
        "V2": 2.1,
        "V4": 2.8,
        "V11": 2.2,
        "V14": -3.1,
        "V17": -2.6,
        **{f"V{i}": 0.0 for i in range(1, 29) if i not in (1, 2, 4, 11, 14, 17)},
    }
    data.update(overrides)
    return data


def test_alembic_0006_creates_explanations_table(tmp_path: Path) -> None:
    db_path = tmp_path / "c3_alembic.db"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        txn_cols = {r[1] for r in conn.execute("PRAGMA table_info(transactions)").fetchall()}

    assert "transaction_explanations" in tables
    assert "features_json" in txn_cols


def test_shap_ad_hoc_and_historical_cached_explain(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "c3_xai.db")))
    with TestClient(app) as client:
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")

        # 1. Viewer cannot call POST /api/v1/explain -> 403
        assert (
            client.post("/api/v1/explain", json=_known_fraud_payload(), headers=viewer_h).status_code
            == 403
        )

        # 2. Analyst calls POST /api/v1/explain (must have zero DB/alert side effects)
        exp_resp = client.post("/api/v1/explain", json=_known_fraud_payload(), headers=analyst_h)
        assert exp_resp.status_code == 200, exp_resp.text
        body = exp_resp.json()
        assert body["explainer_type"] == "tree_shap"
        assert len(body["top_features"]) == 10
        assert len(body["reason_codes"]) >= 1
        assert len(body["anomaly_drivers"]) == 5

        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.process_once()
        txns_before = client.get("/api/v1/transactions", headers=viewer_h)
        assert txns_before.status_code == 200
        assert txns_before.json()["total"] == 0
        alerts_before = client.get("/api/v1/alerts", headers=viewer_h)
        assert alerts_before.status_code == 200
        assert alerts_before.json()["total"] == 0

        # 3. Score a transaction via /detect and verify GET /transactions/{id}/explain works & caches
        det = client.post(
            "/api/v1/detect",
            json=_known_fraud_payload(Amount=80.0, V14=0.0, V17=0.0, V4=0.0),
            headers=analyst_h,
        )
        assert det.status_code == 200
        txn_id = det.json()["transaction_id"]

        # Wait briefly for async AuditWorker to persist transaction
        time.sleep(0.4)

        # 1st GET computes & caches; 2nd GET returns cached=True
        g1 = client.get(f"/api/v1/transactions/{txn_id}/explain", headers=viewer_h)
        assert g1.status_code == 200, g1.text
        assert g1.json()["explainer_type"] == "tree_shap"
        assert g1.json()["cached"] is False

        g2 = client.get(f"/api/v1/transactions/{txn_id}/explain", headers=viewer_h)
        assert g2.status_code == 200
        assert g2.json()["cached"] is True
