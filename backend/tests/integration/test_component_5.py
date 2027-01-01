"""Integration tests for Component 5: Fraud Investigation Centre."""

from __future__ import annotations

from pathlib import Path
import shutil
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


def test_alembic_0008_creates_investigation_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "c5_alembic.db"
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    with sqlite3.connect(db_path) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    for tbl in ("investigation_cases", "case_alerts", "case_notes", "case_audit_log"):
        assert tbl in tables


def test_case_lifecycle_rbac_and_closed_conflict(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "c5_cases.db")))
    with TestClient(app) as client:
        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")

        # Viewer cannot create cases -> 403
        assert (
            client.post(
                "/api/v1/cases",
                json={"title": "Blocked", "account_id": "acct_1", "priority": "HIGH"},
                headers=viewer_h,
            ).status_code
            == 403
        )

        # Analyst creates case linked to alert + txn
        created = client.post(
            "/api/v1/cases",
            json={
                "title": "Shared device fraud ring",
                "account_id": "acct_ring_1",
                "priority": "CRITICAL",
                "alert_ids": ["alert_101"],
                "transaction_ids": ["txn_202"],
            },
            headers=analyst_h,
        )
        assert created.status_code == 201, created.text
        case_id = created.json()["case_id"]
        assert created.json()["status"] == "OPEN"
        assert len(created.json()["links"]) == 2

        # Viewer can read cases and summary
        assert client.get("/api/v1/cases", headers=viewer_h).json()["total"] == 1

        # Assign -> auto-moves OPEN -> IN_REVIEW
        assigned = client.post(
            f"/api/v1/cases/{case_id}/assign",
            json={"assigned_to": "analyst"},
            headers=analyst_h,
        )
        assert assigned.status_code == 200
        assert assigned.json()["status"] == "IN_REVIEW"

        # Add note + escalate
        noted = client.post(
            f"/api/v1/cases/{case_id}/notes",
            json={"body": "Verified 3 accounts sharing dev_shared"},
            headers=analyst_h,
        )
        assert noted.status_code == 200
        assert len(noted.json()["notes"]) == 1

        esc = client.post(
            f"/api/v1/cases/{case_id}/status",
            json={"status": "ESCALATED"},
            headers=analyst_h,
        )
        assert esc.status_code == 200
        assert esc.json()["status"] == "ESCALATED"

        # Close with CONFIRMED_FRAUD disposition
        closed = client.post(
            f"/api/v1/cases/{case_id}/close",
            json={"disposition": "CONFIRMED_FRAUD"},
            headers=analyst_h,
        )
        assert closed.status_code == 200
        assert closed.json()["status"] == "CLOSED"
        assert closed.json()["disposition"] == "CONFIRMED_FRAUD"
        assert len(closed.json()["audit_log"]) == 5

        # Mutating a CLOSED case returns 409 Conflict
        assert (
            client.post(
                f"/api/v1/cases/{case_id}/notes",
                json={"body": "late note"},
                headers=analyst_h,
            ).status_code
            == 409
        )

        summary = client.get("/api/v1/cases/summary", headers=viewer_h).json()
        assert summary["by_status"]["CLOSED"] == 1
        assert summary["by_disposition"]["CONFIRMED_FRAUD"] == 1


def test_closed_loop_retrain_from_case_dispositions(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "c5_retrain.db")))
    with TestClient(app) as client:
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        admin_h = _login(client, "admin", "Admin@FraudShield1")

        # Seed 20 raw transactions and close investigation cases with CONFIRMED_FRAUD / FALSE_POSITIVE labels
        for idx in range(20):
            is_fraud = idx % 2 == 0
            det = client.post(
                "/api/v1/detect/raw",
                json={
                    "timestamp_utc": f"2026-12-30T{(idx % 24):02d}:15:00Z",
                    "Amount": 8500.0 if is_fraud else 45.0,
                    "currency": "USD",
                    "account_id": f"acct_fb_{idx}",
                    "device_id": f"dev_fb_{idx}",
                    "payment_method": "crypto" if is_fraud else "ach",
                    "merchant_id": "merch_fb",
                    "ip_address": f"198.51.100.{idx + 1}",
                },
                headers=analyst_h,
            )
            assert det.status_code == 200
            txn_id = det.json()["transaction_id"]
            if app.state.container.audit_worker is not None:
                app.state.container.audit_worker.process_once()

            c = client.post(
                "/api/v1/cases",
                json={
                    "title": f"Feedback Case {idx}",
                    "account_id": f"acct_fb_{idx}",
                    "priority": "HIGH",
                    "transaction_ids": [txn_id],
                },
                headers=analyst_h,
            )
            assert c.status_code == 201
            case_id = c.json()["case_id"]
            cl = client.post(
                f"/api/v1/cases/{case_id}/close",
                json={"disposition": "CONFIRMED_FRAUD" if is_fraud else "FALSE_POSITIVE"},
                headers=analyst_h,
            )
            assert cl.status_code == 200

        # Viewer/analyst cannot retrain -> 403
        assert client.post("/api/v1/models/retrain", headers=analyst_h).status_code == 403

        # Admin triggers closed-loop retraining
        try:
            rt = client.post(
                "/api/v1/models/retrain?challenger_version=feedback_test_v1&min_samples=16",
                headers=admin_h,
            )
            assert rt.status_code == 200, rt.text
            body = rt.json()
            assert body["status"] == "trained"
            assert body["samples"] == 20
            assert body["confirmed_fraud"] == 10
            assert "promote" in body
        finally:
            shutil.rmtree("artifacts/feedback_test_v1", ignore_errors=True)
