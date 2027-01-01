"""Integration tests for Enterprise v2 capabilities:
Shadow Mode, Dynamic 3DS Challenge, Rule Backtesting, Chargeback Webhooks, and ATO Signals.
"""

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


def test_alembic_0009_creates_enterprise_v2_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "ev2_alembic.db"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    for tbl in ("shadow_predictions", "challenge_verifications", "chargeback_events"):
        assert tbl in tables


def test_shadow_mode_3ds_backtest_chargeback_and_ato(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "ev2_app.db")))
    with TestClient(app) as client:
        admin_h = _login(client, "admin", "Admin@FraudShield1")
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")

        # 1. Enable Shadow Mode with raw_payment_ablation (or v1.0.0)
        sh = client.post("/api/v1/models/v1.0.0/shadow", headers=admin_h)
        assert sh.status_code == 200, sh.text
        assert sh.json()["shadow_version"] == "v1.0.0"

        # 2. Score PCA transaction so shadow prediction is recorded
        pca_payload = {
            "Time": 43200.0,
            "Amount": 4200.0,
            "currency": "USD",
            "account_id": "acct_ev2_1",
            "device_id": "dev_ev2_1",
            **{f"V{i}": 0.0 for i in range(1, 29)},
        }
        r_pca = client.post("/api/v1/detect", json=pca_payload, headers=analyst_h)
        assert r_pca.status_code == 200

        rep = client.get("/api/v1/models/shadow/report", headers=viewer_h)
        assert rep.status_code == 200
        assert rep.json()["total"] == 1
        assert rep.json()["active_shadow_version"] == "v1.0.0"

        # 3. ATO Signals + Dynamic 3DS Step-Up Challenge on /api/v1/detect/raw
        r_raw = client.post(
            "/api/v1/detect/raw",
            json={
                "timestamp_utc": "2027-01-02T14:00:00Z",
                "Amount": 250.0,
                "currency": "USD",
                "account_id": "acct_ev2_ato",
                "device_id": "dev_ev2_ato",
                "payment_method": "card",
                "geo_country": "NG",
                "is_vpn_or_proxy": True,
                "device_age_hours": 2.0,
                "impossible_travel_kmh": 0.0,
                "step_up_enabled": True,
            },
            headers=analyst_h,
        )
        assert r_raw.status_code == 200, r_raw.text
        raw_body = r_raw.json()
        assert raw_body["decision"] == "CHALLENGE"
        assert raw_body["step_up_required"] is True
        chl_id = raw_body["challenge_id"]
        assert chl_id is not None

        # Verify 3DS Challenge -> PASSED -> APPROVE
        ver = client.post(
            f"/api/v1/detect/challenges/{chl_id}/verify",
            json={"passed": True},
            headers=analyst_h,
        )
        assert ver.status_code == 200
        assert ver.json()["status"] == "PASSED"
        assert ver.json()["final_decision"] == "APPROVE"

        # 4. Wait for worker & run Rule Backtesting Simulator
        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.process_once()

        sim = client.post(
            "/api/v1/rules/simulate",
            json={
                "rule_id": "SIM_OVER_1000",
                "name": "Simulate > $1000",
                "condition_type": "AMOUNT_USD_GT",
                "threshold": 1000.0,
                "risk_weight": 0.35,
                "action": "SCORE_BOOST",
                "priority": 50,
            },
            headers=analyst_h,
        )
        assert sim.status_code == 200, sim.text
        assert sim.json()["total_evaluated"] >= 2
        assert sim.json()["matched_count"] >= 1
        assert sim.json()["matched_amount_usd"] >= 4200.0

        # 5. Chargeback Webhook auto-creates CONFIRMED_FRAUD case (and is idempotent)
        txn_id = raw_body["transaction_id"]
        cb1 = client.post(
            "/api/v1/webhooks/chargeback",
            json={
                "transaction_id": txn_id,
                "reason_code": "10.4_OTHER_FRAUD",
                "amount_usd": 250.0,
                "account_id": "acct_ev2_ato",
            },
            headers=analyst_h,
        )
        assert cb1.status_code == 200
        assert cb1.json()["duplicate"] is False
        assert cb1.json()["case_id"] is not None

        cb2 = client.post(
            "/api/v1/webhooks/chargeback",
            json={
                "transaction_id": txn_id,
                "reason_code": "10.4_OTHER_FRAUD",
                "amount_usd": 250.0,
            },
            headers=analyst_h,
        )
        assert cb2.status_code == 200
        assert cb2.json()["duplicate"] is True

        summary = client.get("/api/v1/cases/summary", headers=viewer_h).json()
        assert summary["by_disposition"]["CONFIRMED_FRAUD"] >= 1
