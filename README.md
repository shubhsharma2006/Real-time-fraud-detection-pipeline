# FraudShield AI — Hybrid Financial Fraud Detection Platform (All 6 Components)

[![FraudShield AI CI](https://github.com/shubhsharma2006/Real-time-fraud-detection-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/shubhsharma2006/Real-time-fraud-detection-pipeline/actions/workflows/ci.yml)

An enterprise-oriented, distributed MVP for real-time financial fraud detection combining **Hybrid ML Fraud Detection**, **Real-Time Transaction Intelligence**, **Explainable AI (SHAP)**, **Graph-Based Fraud Detection**, **Fraud Investigation Centre**, and **MLOps & Model Monitoring** with a **React + TypeScript Console**.

## Implemented Capabilities
- **Component 1 — Hybrid ML Fraud Detection**:
  - `SupervisedMLService` — Calibrated `RandomForestClassifier` + `HistGradientBoostingClassifier` ensemble (`TimeSeriesSplit` calibration) with SHA-256 artifact verification.
  - `AnomalyDetectionService` — `IsolationForest` trained strictly on legitimate transactions to flag zero-day / out-of-distribution behavior.
  - `RuleEngineService` — Priority-ordered, currency-aware deterministic rules with blocklist precedence, RBAC-gated overrides, and immutable `rule_audit_log`.
  - `HybridDetectionService` — Shared 3-engine fusion (`compute_hybrid_scores()` across offline evaluation and online `APPROVE` / `REVIEW` / `BLOCK` scoring), idempotency keys, sliding-window velocity counters, async audit queueing, plus `POST /api/v1/detect/raw` (`RawPaymentRequest`) backed by trained non-PCA `raw_payment_v1` models.
- **Component 1.1 — Production-Readiness Hardening**:
  - Versioned **Alembic** database migrations (`0001`–`0008`) supporting PostgreSQL (`LOCAL_MODE=false`) and SQLite (`LOCAL_MODE=true`).
  - **Graceful Redis Degradation**, **Controlled DLQ Replay** (`/api/v1/admin/dlq`), **JWT + 3-Role RBAC** (`admin`, `analyst`, `viewer`), token revocation (`jti`), fail-closed production secret validation, viewer-protected `/metrics`, and multi-replica state sync.
- **Component 2 — Real-Time Transaction Intelligence**:
  - **Async Alerting Engine** (`AuditWorker` + bounded sliding-window `ZSET` device/IP fan-out + trusted allowlists), **Alert Burst Grouping**, **Transactional Outbox** (`SELECT ... FOR UPDATE SKIP LOCKED`, `MAX_ATTEMPTS=5`), and **Shared SSE Broadcaster** (`/api/v1/stream/events` with `Last-Event-ID` replay).
- **Component 3 — Explainable AI (SHAP)**:
  - `ExplainerService` (`shap.TreeExplainer` for RF + HistGB + `RobustScaler` anomaly drivers + reason codes), async pre-computation for `REVIEW`/`BLOCK` transactions (`0006_transaction_explanations`), `/api/v1/transactions/{id}/explain`, side-effect-free `POST /api/v1/explain`, and `ShapWaterfall` UI.
- **Component 4 — Graph-Based Fraud Detection**:
  - PostgreSQL/SQLite `entity_edges` (`0007_entity_graph`), `GraphService` bounded 2-hop BFS ring detection (`TRUSTED_SHARED_IPS` allowlist-aware) fused into `HybridDetectionService`, `/api/v1/graph/entity/...`, `/api/v1/graph/rings`, `/metrics/prometheus`, and interactive **Graph Explorer** UI.
- **Component 5 — Fraud Investigation Centre**:
  - Persistent `investigation_cases`, `case_alerts`, `case_notes`, and immutable `case_audit_log` (`0008_investigation_cases`), `/api/v1/cases` lifecycle (`OPEN` → `IN_REVIEW` → `ESCALATED` → `CLOSED` with `CONFIRMED_FRAUD` / `FALSE_POSITIVE` / `INCONCLUSIVE` dispositions), one-click **Create Case** from Live Monitor alerts, and **Investigation Centre** UI.
- **Component 6 — MLOps & Model Monitoring**:
  - `ml/monitor_drift.py` — **PSI (Population Stability Index)** feature drift monitoring (`GET /api/v1/models/{version}/drift`), **Champion vs. Challenger promotion gate** (`GET /api/v1/models/compare`), versioned SHA-256 registry & rollback, and **Model Analytics** dashboard showing live PSI drift, gate verdicts, and Component 5 feedback counts.

## Architecture Overview
```text
React + TypeScript Console (Nginx / Vite)
   │  JWT Bearer Auth + SSE (/api/v1/stream/events)
   ▼
FastAPI Gateway (backend/src/fraudshield/api/v1/)
   ├── /detect, /detect/batch, /detect/raw ──► HybridDetectionService (ML + Anomaly + Rules + Graph)
   ├── /transactions/{id}/explain, /explain ─► ExplainerService (SHAP TreeExplainer + Anomaly Drivers)
   ├── /graph/entity/..., /graph/rings       ─► GraphService (2-hop BFS on entity_edges)
   ├── /cases, /cases/{id}/close             ─► CaseRepository (Investigation Centre + Feedback Labels)
   ├── /models/{v}/drift, /models/compare    ─► MLOps PSI Drift & Challenger Promotion Gate
   └── /alerts, /rules, /stream/events, /metrics/prometheus
   │
   ├──► PostgreSQL / SQLite (Alembic 0001–0008)
   └──► Redis + AuditWorker + OutboxPublisher (idempotency, velocity, fan-out ZSET, DLQ, async SHAP & Graph)
```

## Project Structure
```text
├── ml/                  # PCA & non-PCA raw-payment trainers, PSI drift monitor, calibration, evaluation
├── artifacts/           # Versioned model cards, fusion configs, baseline histograms (binaries excluded from Git)
├── backend/
│   ├── alembic/         # Database migrations (0001_initial_schema -> 0008_investigation_cases)
│   ├── src/fraudshield/ # FastAPI gateway, core/RBAC, schemas, ORM models, repos, services, workers
│   └── tests/           # Unit & integration tests (47 tests)
├── frontend/            # React + TypeScript + Vite + Tailwind + Recharts SPA (8 Vitest tests)
├── simulator/           # Stream producer, sequential ASGI benchmark, concurrent load tester
└── infrastructure/      # Dockerfiles (auto-trains artifacts if missing), nginx.conf, docker-compose.yml
```

## Observed ML Performance

### 1. Public PCA Benchmark (`artifacts/v1.0.0/model_card.json` — Kaggle `creditcardfraud`, `test = 42,722`, `52` frauds)
| Engine | ROC-AUC | PR-AUC | Recall @ Top 1% | Precision (`0.55`) | Recall (`0.55`) | FPR (`0.55`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Logistic Regression (Baseline) | `0.98088` | `0.77349` | `82.69%` | `4.62%` | `86.54%` | `0.02177` |
| Supervised Ensemble (`RF + HistGB`) | `0.95323` | `0.73610` | `82.69%` | `87.80%` | `69.23%` | `0.00012` |
| Anomaly Detector (`IsolationForest`) | `0.93375` | `0.03255` | `48.08%` | `2.33%` | `71.15%` | `0.03635` |
| **Hybrid ML Fusion (3-Engine)** | `0.94629` | `0.43528` | `78.85%` | `18.88%` | `71.15%` | `0.00373` |

### 2. Non-PCA Raw-Payment Pipeline (Full `6.36M`-row PaySim, un-sampled `test = 954,393`, `4,008` frauds)
| Run | ROC-AUC | PR-AUC | Recall @ Top 1% | Recall @ Top 5% | Block Precision / Recall |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `raw_payment_v1` (all 14 causal features) | `0.99996` | `0.99839` | `99.98%` | `99.98%` | `99.97%` / `99.60%` (`0.65`) |
| `raw_payment_ablation` (no balance-drain features) | `0.93348` | `0.47896` | `65.10%` | `82.91%` | `48.70%` / `49.23%` (`0.45`) |

> Note: PaySim fraudsters almost always drain the full origin account balance, which is why `raw_payment_v1` reaches `0.99839` PR-AUC. The `raw_payment_ablation` run (`0.47896` PR-AUC vs. `0.15969` Logistic baseline) isolates purely behavioral/velocity/payment-method signal.

## Quick Start

### Distributed Stack (Docker Compose)
```bash
docker compose -f infrastructure/docker-compose.yml up -d --build
```
- **Frontend Console**: `http://127.0.0.1:5173` (development bootstrap accounts: `admin`, `analyst`, `viewer` — see `.env.example` / `config.py`)
- **API Docs**: `http://127.0.0.1:8001/docs`

### Local Development Mode
```bash
# 1. Install Python & Frontend dependencies
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
npm --prefix frontend install

# 2. Train models (optional: place creditcard.csv / PaySim CSV locally)
.venv/bin/python -m ml.run_pipeline --version v1.0.0 --public-csv data/raw/creditcard.csv
.venv/bin/python -m ml.train_raw_pipeline --version raw_payment_v1

# 3. Run database migrations & start FastAPI backend
PYTHONPATH=.:backend/src .venv/bin/alembic -c backend/alembic.ini upgrade head
PYTHONPATH=.:backend/src .venv/bin/uvicorn fraudshield.main:app --host 127.0.0.1 --port 8001 --reload

# 4. Start React frontend
npm --prefix frontend run dev
```

## Automated Verification & CI
GitHub Actions CI ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs both backend/ML tests (`pytest -v`) and frontend build/tests (`npm --prefix frontend run build` + `vitest`) on every push and pull request.

```bash
# Backend & ML tests (47 tests)
.venv/bin/pytest -v

# Frontend TypeScript build & Vitest (8 tests)
npm --prefix frontend run build
cd frontend && ./node_modules/.bin/vitest run
```
