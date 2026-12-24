"""Integration tests for Component 1.1: JWT Auth, 3-role RBAC, and Multi-Replica State Sync."""

from __future__ import annotations

from pathlib import Path
import shutil

from fastapi.testclient import TestClient

from fraudshield.api.dependencies import build_container
from fraudshield.core.config import Settings
from fraudshield.main import create_app
from fraudshield.schemas.rule import RuleCreate


def _txn_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 20_000.0,
        "Amount": 75.0,
        "currency": "USD",
        "account_id": "acct_c11",
        "device_id": "dev_c11",
        **{f"V{i}": 0.0 for i in range(1, 29)},
    }
    data.update(overrides)
    return data


def _login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_jwt_login_logout_revocation_and_3role_rbac(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "jwt_rbac.db")))
    with TestClient(app) as client:
        bad = client.post("/api/v1/auth/login", json={"username": "admin", "password": "wrong"})
        assert bad.status_code == 401

        viewer_h = _login(client, "viewer", "Viewer@FraudShield1")
        analyst_h = _login(client, "analyst", "Analyst@FraudShield1")
        admin_h = _login(client, "admin", "Admin@FraudShield1")

        # Viewer can read, cannot score or mutate
        assert client.get("/api/v1/transactions", headers=viewer_h).status_code == 200
        assert client.get("/api/v1/rules", headers=viewer_h).status_code == 200
        assert client.post("/api/v1/detect", json=_txn_payload(), headers=viewer_h).status_code == 403

        # Analyst can score, cannot mutate rules or replay DLQ
        assert client.post("/api/v1/detect", json=_txn_payload(), headers=analyst_h).status_code == 200
        assert client.post("/api/v1/admin/dlq/replay", headers=analyst_h).status_code == 403

        # Admin can access DLQ replay
        assert client.post("/api/v1/admin/dlq/replay", headers=admin_h).status_code == 200

        # Logout revokes JWT
        assert client.post("/api/v1/auth/logout", headers=analyst_h).status_code == 200
        assert client.post("/api/v1/detect", json=_txn_payload(), headers=analyst_h).status_code == 401


def test_multi_replica_rule_model_and_rate_limit_sync(tmp_path: Path) -> None:
    art_dir = tmp_path / "artifacts"
    shutil.copytree("artifacts/v1.0.0", art_dir / "v1.0.0")
    shutil.copytree("artifacts/v1.0.0", art_dir / "v1.0.1")

    settings = Settings(
        LOCAL_MODE=True,
        LOCAL_DB_PATH=str(tmp_path / "shared_replicas.db"),
        ARTIFACTS_DIR=art_dir,
        ACTIVE_MODEL_VERSION="v1.0.0",
        RATE_LIMIT_PER_MINUTE=4,
    )
    # Two independent API containers sharing the same DB and cache backend
    replica_1 = build_container(settings)
    replica_2 = build_container(settings)
    replica_2.cache_repo = replica_1.cache_repo
    replica_2.rule_service._cache_repo = replica_1.cache_repo
    replica_2.hybrid_service.cache_repo = replica_1.cache_repo

    app1 = create_app(settings=settings, container=replica_1)
    app2 = create_app(settings=settings, container=replica_2)

    with TestClient(app1) as c1, TestClient(app2) as c2:
        admin_h = _login(c1, "admin", "Admin@FraudShield1")
        analyst_h = _login(c1, "analyst", "Analyst@FraudShield1")

        # 1. Create rule on Replica 1 -> Replica 2 sees it automatically
        replica_1.rule_service.create_rule(
            RuleCreate(
                rule_id="RULE_REPLICA_SYNC",
                name="Synced Rule",
                condition_type="AMOUNT_USD_GT",
                threshold=1500.0,
                risk_weight=0.35,
            ),
            actor="admin",
        )
        rules_on_2 = c2.get("/api/v1/rules", headers=analyst_h).json()
        assert any(r["rule_id"] == "RULE_REPLICA_SYNC" for r in rules_on_2)

        # 2. Activate v1.0.1 on Replica 1 -> Replica 2 serves v1.0.1
        assert c1.post("/api/v1/models/v1.0.1/activate", headers=admin_h).status_code == 200
        pred2 = c2.post("/api/v1/detect", json=_txn_payload(), headers=analyst_h)
        assert pred2.status_code == 200
        assert pred2.json()["model_version"] == "v1.0.1"

        # 3. Shared rate limit across Replica 1 & Replica 2 (limit=4, 1st already used above + 2 login calls)
        # Send requests across both replicas until 429 triggers
        statuses = [
            c1.post("/api/v1/detect", json=_txn_payload(), headers=analyst_h).status_code,
            c2.post("/api/v1/detect", json=_txn_payload(), headers=analyst_h).status_code,
        ]
        assert 429 in statuses
