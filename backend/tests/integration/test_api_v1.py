"""Integration tests for FastAPI v1 routes, RBAC, idempotency, and model endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from fraudshield.core.config import Settings
from fraudshield.main import create_app

ANALYST_HEADERS = {"X-API-Key": "dev-analyst-key-change-me"}
ADMIN_HEADERS = {"X-API-Key": "dev-admin-key-change-me"}


def _txn_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 12_000.0,
        "Amount": 120.0,
        "currency": "EUR",
        "account_id": "acct_int_1",
        "device_id": "dev_int_1",
        **{f"V{i}": 0.0 for i in range(1, 29)},
    }
    data.update(overrides)
    return data


def test_health_and_detect_endpoints(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "test1.db")))
    with TestClient(app) as client:
        live = client.get("/health/live")
        assert live.status_code == 200
        assert live.json()["status"] == "ok"

        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"
        assert "X-Request-ID" in ready.headers

        # Unauthenticated request -> 401
        unauth = client.post("/api/v1/detect", json=_txn_payload())
        assert unauth.status_code == 401

        # Authenticated detect + idempotency
        p1 = client.post("/api/v1/detect", json=_txn_payload(idempotency_key="api-idem-1"), headers=ANALYST_HEADERS)
        assert p1.status_code == 200
        body1 = p1.json()
        assert body1["currency"] == "EUR"
        assert body1["idempotent_replay"] is False

        p2 = client.post("/api/v1/detect", json=_txn_payload(idempotency_key="api-idem-1"), headers=ANALYST_HEADERS)
        assert p2.status_code == 200
        assert p2.json()["idempotent_replay"] is True
        assert p2.json()["transaction_id"] == body1["transaction_id"]

        # Batch detect
        batch = client.post(
            "/api/v1/detect/batch",
            json={"transactions": [_txn_payload(), _txn_payload(Amount=6000.0)]},
            headers=ANALYST_HEADERS,
        )
        assert batch.status_code == 200
        assert batch.json()["total_processed"] == 2


def test_rules_rbac_and_audit_history(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "test2.db")))
    with TestClient(app) as client:
        # Analyst can read rules
        r_list = client.get("/api/v1/rules", headers=ANALYST_HEADERS)
        assert r_list.status_code == 200
        assert len(r_list.json()) >= 5

        # Analyst cannot create rules -> 403
        new_rule = {
            "rule_id": "RULE_TEST_CUSTOM",
            "name": "Test Custom Rule",
            "condition_type": "AMOUNT_USD_GT",
            "threshold": 2000.0,
            "risk_weight": 0.30,
            "action": "SCORE_BOOST",
            "allow_override": False,
            "priority": 50,
            "enabled": True,
        }
        forbidden = client.post("/api/v1/rules", json=new_rule, headers=ANALYST_HEADERS)
        assert forbidden.status_code == 403

        # Admin can create and update rules, generating audit history
        created = client.post("/api/v1/rules", json=new_rule, headers=ADMIN_HEADERS)
        assert created.status_code == 201

        audit = client.get("/api/v1/rules/audit", headers=ANALYST_HEADERS)
        assert audit.status_code == 200
        assert any(a["rule_id"] == "RULE_TEST_CUSTOM" and a["operation"] == "CREATE" for a in audit.json())


def test_model_registry_and_active_card(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "test3.db")))
    with TestClient(app) as client:
        models_resp = client.get("/api/v1/models", headers=ANALYST_HEADERS)
        assert models_resp.status_code == 200
        assert models_resp.json()["active_version"] == "v1.0.0"

        card_resp = client.get("/api/v1/models/active", headers=ANALYST_HEADERS)
        assert card_resp.status_code == 200
        assert "checksums_sha256" in card_resp.json()
