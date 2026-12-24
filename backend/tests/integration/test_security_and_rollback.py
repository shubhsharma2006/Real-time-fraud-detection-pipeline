"""Security, rate-limiting, input-validation, and model-rollback integration tests."""

from __future__ import annotations

from pathlib import Path
import shutil

from fastapi.testclient import TestClient

from fraudshield.core.config import Settings
from fraudshield.main import create_app

ANALYST_HEADERS = {"X-API-Key": "dev-analyst-key-change-me"}
ADMIN_HEADERS = {"X-API-Key": "dev-admin-key-change-me"}


def _txn_payload(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "Time": 15_000.0,
        "Amount": 95.0,
        "currency": "USD",
        "account_id": "acct_sec_1",
        "device_id": "dev_sec_1",
        **{f"V{i}": 0.0 for i in range(1, 29)},
    }
    data.update(overrides)
    return data


def test_input_validation_rejects_bad_currency_and_negative_amount(tmp_path: Path) -> None:
    app = create_app(settings=Settings(LOCAL_DB_PATH=str(tmp_path / "sec1.db")))
    with TestClient(app) as client:
        bad_curr = client.post("/api/v1/detect", json=_txn_payload(currency="XYZ"), headers=ANALYST_HEADERS)
        assert bad_curr.status_code == 422

        bad_amt = client.post("/api/v1/detect", json=_txn_payload(Amount=-10.0), headers=ANALYST_HEADERS)
        assert bad_amt.status_code == 422


def test_rate_limiter_enforces_per_minute_limit(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(LOCAL_DB_PATH=str(tmp_path / "sec2.db"), RATE_LIMIT_PER_MINUTE=3)
    )
    with TestClient(app) as client:
        for _ in range(3):
            res = client.post("/api/v1/detect", json=_txn_payload(), headers=ANALYST_HEADERS)
            assert res.status_code == 200
        blocked = client.post("/api/v1/detect", json=_txn_payload(), headers=ANALYST_HEADERS)
        assert blocked.status_code == 429
        assert blocked.json()["error_code"] == "RATE_LIMIT_EXCEEDED"


def test_model_promotion_and_rollback_rbac(tmp_path: Path) -> None:
    # Copy v1.0.0 artifacts to a temp artifacts dir and clone as v1.0.1
    art_dir = tmp_path / "artifacts"
    shutil.copytree("artifacts/v1.0.0", art_dir / "v1.0.0")
    shutil.copytree("artifacts/v1.0.0", art_dir / "v1.0.1")

    app = create_app(
        settings=Settings(
            LOCAL_DB_PATH=str(tmp_path / "sec3.db"),
            ARTIFACTS_DIR=art_dir,
            ACTIVE_MODEL_VERSION="v1.0.0",
            RATE_LIMIT_PER_MINUTE=500,
        )
    )
    with TestClient(app) as client:
        # Analyst cannot promote/rollback -> 403
        forb = client.post("/api/v1/models/v1.0.1/activate", headers=ANALYST_HEADERS)
        assert forb.status_code == 403

        # Admin promotes v1.0.1
        prom = client.post("/api/v1/models/v1.0.1/activate", headers=ADMIN_HEADERS)
        assert prom.status_code == 200
        assert prom.json()["active_version"] == "v1.0.1"

        # Verify subsequent prediction uses v1.0.1
        pred = client.post("/api/v1/detect", json=_txn_payload(), headers=ANALYST_HEADERS)
        assert pred.status_code == 200
        assert pred.json()["model_version"] == "v1.0.1"

        # Admin rolls back to v1.0.0
        rb = client.post("/api/v1/models/v1.0.0/activate", headers=ADMIN_HEADERS)
        assert rb.status_code == 200
        assert rb.json()["active_version"] == "v1.0.0"
