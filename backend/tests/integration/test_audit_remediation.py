"""Tests verifying all 5 technical audit remediation fixes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd
import pytest

from fraudshield.core.config import Settings
from fraudshield.main import create_app
from ml.calibrate_fusion import compute_hybrid_scores
from ml.features import compute_offline_rule_scores


def test_production_settings_fail_closed_on_default_secrets() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(APP_ENV="production")

    ok = Settings(
        APP_ENV="production",
        LOCAL_MODE=False,
        JWT_SECRET_KEY="prod-super-secret-jwt-key-minimum-32-bytes-long",
        API_KEY_ANALYST="prod-analyst-key-xyz",
        API_KEY_ADMIN="prod-admin-key-xyz",
        BOOTSTRAP_ADMIN_PASSWORD="StrongProdPassword!99",
        DATABASE_URL="postgresql+psycopg://produser:StrongDbPass99@db:5432/fraudshield",
    )
    assert ok.APP_ENV == "production"


def test_metrics_requires_viewer_authentication(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "metrics_auth.db")))
    with TestClient(app) as client:
        assert client.get("/metrics").status_code == 401
        tok = client.post(
            "/api/v1/auth/login",
            json={"username": "viewer", "password": "Viewer@FraudShield1"},
        ).json()["access_token"]
        res = client.get("/metrics", headers={"Authorization": f"Bearer {tok}"})
        assert res.status_code == 200
        assert "requests_total" in res.json()


def test_offline_rule_scores_and_zero_day_anomaly_escalation() -> None:
    df = pd.DataFrame(
        [
            {"Time": 7200.0, "Amount": 6000.0},   # odd hour + >5000 -> 0.40 + 0.35 = 0.75
            {"Time": 43200.0, "Amount": 100.0},   # normal -> 0.0
        ]
    )
    e = compute_offline_rule_scores(df)
    assert np.allclose(e, [0.75, 0.0])

    # Extreme zero-day anomaly (A=0.98, S=0.0, E=0.0) escalates above 0.65 block threshold
    fused = compute_hybrid_scores(
        s=np.array([0.0]),
        a=np.array([0.98]),
        e=np.array([0.0]),
        w_supervised=0.55,
        w_anomaly=0.25,
        w_rule=0.20,
    )
    assert fused[0] >= 0.65


def test_detect_raw_payment_endpoint_without_pca(tmp_path) -> None:
    app = create_app(Settings(LOCAL_DB_PATH=str(tmp_path / "raw_detect.db")))
    with TestClient(app) as client:
        tok = client.post(
            "/api/v1/auth/login",
            json={"username": "analyst", "password": "Analyst@FraudShield1"},
        ).json()["access_token"]
        res = client.post(
            "/api/v1/detect/raw",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "timestamp_utc": "2026-12-25T02:30:00Z",
                "Amount": 6500.0,
                "currency": "EUR",
                "account_id": "acct_raw_1",
                "device_id": "dev_raw_1",
                "payment_method": "virtual_card",
                "merchant_id": "merch_raw_1",
                "ip_address": "10.0.0.5",
                "customer_tier": "standard",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["model_version"] == "raw_payment_v1"
        assert body["decision"] in {"REVIEW", "BLOCK"}
        assert body["amount_usd"] == 7020.0

        # Ensure AuditWorker pre-computes raw explanation instead of routing REVIEW/BLOCK to DLQ
        txn_id = body["transaction_id"]
        if app.state.container.audit_worker is not None:
            app.state.container.audit_worker.process_once()
        dlq_count = app.state.container.cache_repo.dlq_size() if app.state.container.cache_repo else 0
        assert dlq_count == 0

        viewer_tok = client.post(
            "/api/v1/auth/login",
            json={"username": "viewer", "password": "Viewer@FraudShield1"},
        ).json()["access_token"]
        exp_res = client.get(
            f"/api/v1/transactions/{txn_id}/explain",
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert exp_res.status_code == 200, exp_res.text
        exp_body = exp_res.json()
        assert exp_body["model_version"] == "raw_payment_v1"
        assert len(exp_body["reason_codes"]) >= 1

        # MLOps drift & challenger comparison routes
        drift_res = client.get(
            "/api/v1/models/raw_payment_v1/drift",
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert drift_res.status_code == 200, drift_res.text
        assert drift_res.json()["overall_status"] in {"STABLE", "WARNING", "CRITICAL", "NO_DATA"}

        cmp_res = client.get(
            "/api/v1/models/compare?champion=v1.0.0&challenger=raw_payment_v1",
            headers={"Authorization": f"Bearer {viewer_tok}"},
        )
        assert cmp_res.status_code == 200, cmp_res.text
        assert "promote" in cmp_res.json()
