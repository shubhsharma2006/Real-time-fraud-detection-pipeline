# FraudShield AI — Hybrid Financial Fraud Detection Platform (Components 1, 1.1, 2 & 3)

An enterprise-oriented, distributed MVP for real-time financial fraud detection, transaction intelligence, and explainable AI combining **Hybrid ML Fraud Detection**, **Real-Time Alerting & SSE Streaming**, **SHAP Explainability**, and a **React + TypeScript Investigation Console**.

## Implemented Capabilities
- **Component 1 — Hybrid ML Fraud Detection**:
  - `SupervisedMLService` — Calibrated `RandomForestClassifier` + `HistGradientBoostingClassifier` ensemble (`TimeSeriesSplit` calibration) with SHA-256 artifact verification.
  - `AnomalyDetectionService` — `IsolationForest` trained strictly on legitimate transactions to flag zero-day / out-of-distribution behavior.
  - `RuleEngineService` — Priority-ordered, currency-aware deterministic rules with blocklist precedence, RBAC-gated overrides, and immutable `rule_audit_log`.
  - `HybridDetectionService` — Shared 3-engine fusion (`compute_hybrid_scores()` across offline evaluation and online `APPROVE` / `REVIEW` / `BLOCK` scoring), idempotency keys, sliding-window velocity counters, async audit queueing, plus `POST /api/v1/detect/raw` (`RawPaymentRequest`) for non-PCA payment-gateway payloads.
- **Component 1.1 — Production-Readiness Hardening**:
  - Versioned **Alembic** database migrations (`0001`–`0006`) supporting PostgreSQL (`LOCAL_MODE=false`) and SQLite (`LOCAL_MODE=true`).
  - **Graceful Redis Degradation** — DB idempotency fallback, explicit `velocity_available=False` + `degraded=True` flag, and synchronous DB audit persistence when Redis is unreachable.
  - **Controlled DLQ Replay** — Admin-only `/api/v1/admin/dlq` & `/api/v1/admin/dlq/replay` with schema validation and `dlq_replay_audit`.
  - **JWT + 3-Role RBAC** (`admin`, `analyst`, `viewer`), token revocation (`jti`), fail-closed production secret validation, viewer-protected `/metrics`, and multi-replica state sync (`system_state` + Redis Pub/Sub + shared Lua rate limiter).
- **Component 2 — Real-Time Transaction Intelligence**:
  - **Async Alerting Engine** — Decoupled from `/api/v1/detect` hot path via `AuditWorker`, evaluating high-risk scores, velocity spikes, and bounded sliding-window `ZSET` device/IP fan-out (with trusted IP/device allowlists).
  - **Alert Burst Grouping** — Groups repeated `OPEN` alerts within `ALERT_COOLDOWN_SECONDS` (`occurrence_count`, `first_seen_at`, `last_seen_at`, preserved `transaction_ids`) while keeping `ACKNOWLEDGED`/`RESOLVED` alerts immutable.
  - **Transactional Outbox & Redis Streams** — Atomic `alerts` + `event_outbox` commits drained by `OutboxPublisher` (`SELECT ... FOR UPDATE SKIP LOCKED`, `MAX_ATTEMPTS=5` dead-lettering).
  - **Shared SSE Broadcaster (`/api/v1/stream/events`)** — Single tailer fanning out to bounded client queues (`MAX_SSE_CONNECTIONS`), `Authorization: Bearer <jwt>` auth, `Last-Event-ID` replay, and DB outbox fallback.
- **Component 3 — Explainable AI (SHAP)**:
  - `ExplainerService` — Pre-initialized `shap.TreeExplainer` for both `RandomForestClassifier` (`0.45`) and `HistGradientBoostingClassifier` (`0.55`), `RobustScaler` anomaly feature deviations, and human-readable reason codes.
  - **Async Pre-Computation & Persistence** — `AuditWorker` pre-computes and caches explanations in `transaction_explanations` (Alembic `0006`) for `REVIEW`/`BLOCK` transactions with zero added latency on `/api/v1/detect`.
  - **Explainability Endpoints & UI** — `GET /api/v1/transactions/{transaction_id}/explain` (`viewer+`), `POST /api/v1/explain` (`analyst+`), and interactive `ShapWaterfall` visualizations in **Transaction Tester** and **Transaction Explorer**.
- **React + TypeScript Console (`frontend/`)**: JWT Login, Live Intelligence Monitor (SSE feed, severity/status filters, atomic Acknowledge/Resolve), Transaction Tester (with SHAP waterfall), Rule Administration, Transaction Explorer (with on-demand/cached SHAP drawer), and Model Analytics.

## Architecture Overview
```text
React + TypeScript Console (Nginx / Vite)
   │  JWT Bearer Auth + SSE (/api/v1/stream/events)
   ▼
FastAPI Gateway (backend/src/fraudshield/api/v1/)
   ├── /detect, /detect/batch, /detect/raw ──► HybridDetectionService (Supervised + Anomaly + Rules)
   ├── /transactions/{id}/explain, /explain ─► ExplainerService (SHAP TreeExplainer + Anomaly Deviations)
   ├── /rules, /models, /alerts, /admin/dlq  ─► RBAC-Protected Domain Services
   └── /stream/events                        ─► Shared SSEBroadcaster (Redis Streams + Outbox Replay)
   │
   ├──► PostgreSQL / SQLite (transactions, rules, alerts, event_outbox, transaction_explanations)
   └──► Redis + AuditWorker + OutboxPublisher (idempotency, velocity, fan-out ZSET, DLQ, async SHAP)
```

## Project Structure
```text
├── ml/                  # Shared PCA & raw-payment features, data audit/loader, trainers, fusion calibration, drift eval
├── artifacts/v1.0.0/    # Versioned models, fusion_config.json, feature_stats.json, model_card.json
├── backend/
│   ├── alembic/         # Database migrations (0001_initial_schema -> 0006_transaction_explanations)
│   ├── src/fraudshield/ # FastAPI gateway, core/RBAC, schemas, ORM models, repos, services, workers
│   └── tests/           # Unit & integration tests (42 tests)
├── frontend/            # React + TypeScript + Vite + Tailwind + Recharts SPA (5 Vitest tests)
├── simulator/           # Stream producer, sequential ASGI benchmark, concurrent load tester
└── infrastructure/      # Dockerfiles (auto-trains artifacts if missing), nginx.conf, docker-compose.yml
```

## Observed ML Performance (`artifacts/v1.0.0/model_card.json`)
Trained on the chronological `70/15/15` split of Kaggle `mlg-ulb/creditcardfraud` (`284,807` rows, `492` frauds, `0.1727%` fraud rate; 3-engine fusion weights `0.55 S + 0.25 A + 0.20 E` with `review_threshold=0.25`, `block_threshold=0.55`):

### Public Baseline (`test = 42,722`, `52` frauds)
| Engine | ROC-AUC | PR-AUC | Recall @ Top 1% | Precision (`0.55`) | Recall (`0.55`) | FPR (`0.55`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Logistic Regression (Baseline) | `0.98088` | `0.77349` | `82.69%` | `4.62%` | `86.54%` | `0.02177` |
| Supervised Ensemble (`RF + HistGB`) | `0.95323` | `0.73610` | `82.69%` | `87.80%` | `69.23%` | `0.00012` |
| Anomaly Detector (`IsolationForest`) | `0.93375` | `0.03255` | `48.08%` | `2.33%` | `71.15%` | `0.03635` |
| **Hybrid ML Fusion (3-Engine)** | `0.94629` | `0.43528` | `78.85%` | `18.88%` | `71.15%` | `0.00373` |

- **Public Temporal Drift (`temporal_drift_windows`, 3 sequential slices)**:
  - Window 1 (`n=14,240`, `30` frauds): `ROC-AUC=0.95660`, `PR-AUC=0.53416`, `Recall@1%=76.67%`
  - Window 2 (`n=14,241`, `11` frauds): `ROC-AUC=0.96491`, `PR-AUC=0.52160`, `Recall@1%=90.91%`
  - Window 3 (`n=14,241`, `11` frauds): `ROC-AUC=0.89944`, `PR-AUC=0.13064`, `Recall@1%=54.55%`

### Out-of-Distribution Synthetic Scenarios (`test = 3,000`, `131` frauds — `41` known, `90` time-isolated zero-day)
| Engine / Slice | ROC-AUC | PR-AUC | Recall @ Top 1% | Recall @ Top 5% |
| :--- | :---: | :---: | :---: | :---: |
| Logistic Baseline | `0.73244` | `0.33489` | `16.79%` | `38.17%` |
| Supervised Ensemble (`RF + HistGB`) | `0.84909` | `0.22446` | `9.16%` | `30.53%` |
| Anomaly Detector (`IsolationForest`) | `0.92257` | `0.61787` | `20.61%` | `63.36%` |
| **Hybrid ML Fusion (All Synthetic)** | **`0.92780`** | **`0.62644`** | **`20.61%`** | **`64.12%`** |
| Hybrid — Known Pattern Slice (`41` frauds) | `0.88181` | `0.34833` | `34.15%` | `53.66%` |
| Hybrid — Zero-Day Only Slice (`90` frauds) | `0.94875` | `0.62865` | `27.78%` | `73.33%` |

## Quick Start

### Distributed Stack (Docker Compose)
```bash
docker compose -f infrastructure/docker-compose.yml up -d --build
```
- **Frontend Console**: `http://127.0.0.1:5173` (development bootstrap accounts: `admin`, `analyst`, `viewer` — see `.env.example` / `config.py`)
- **API Docs**: `http://127.0.0.1:8001/docs`
- `infrastructure/Dockerfile.api` automatically runs `python -m ml.run_pipeline` at image build time if `.joblib` model binaries are not present locally.

### Local Development Mode
```bash
# 1. Install Python & Frontend dependencies
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
npm --prefix frontend install

# 2. Train & audit models (optional: place creditcard.csv at data/raw/creditcard.csv)
.venv/bin/python -m ml.run_pipeline --version v1.0.0 --public-csv data/raw/creditcard.csv

# 3. Run database migrations & start FastAPI backend
.venv/bin/alembic -c backend/alembic.ini upgrade head
PYTHONPATH=.:backend/src .venv/bin/uvicorn fraudshield.main:app --host 127.0.0.1 --port 8001 --reload

# 4. Start React frontend
npm --prefix frontend run dev

# 5. Run stream producer, sequential benchmark, or concurrent load test
.venv/bin/python simulator/stream_producer.py --count 25 --interval 0.5
PYTHONPATH=.:backend/src .venv/bin/python simulator/benchmark_latency.py
.venv/bin/python simulator/load_test.py --url http://127.0.0.1:8001 --levels 5,15,30 --requests 30
```

## Observed System Benchmarks (Separated Configurations)
- **Sequential In-Process ASGI (`1` client, `100` requests, `LOCAL_MODE=true`, `n_jobs=1`)**: `p50=96.12ms`, `p95=145.40ms`, `p99=183.47ms`, `9.9 req/s`.
- **Concurrent Dockerized Stack (`1` Uvicorn worker + Postgres + Redis + async Alert/Outbox workers, `30` requests/level)**:
  - `concurrency=5`: `p50=321.88ms`, `p95=375.97ms`, `15.03 req/s`, `0` errors, `0` degraded
  - `concurrency=15`: `p50=925.91ms`, `p95=1275.54ms`, `15.02 req/s`, `0` errors, `0` degraded
  - `concurrency=30`: `p50=1712.63ms`, `p95=1793.68ms`, `16.57 req/s`, `0` errors, `0` degraded

## Automated Verification
```bash
# Backend & ML tests (42 tests)
.venv/bin/pytest -v

# Frontend TypeScript build & Vitest (5 tests)
npm --prefix frontend run build
cd frontend && ./node_modules/.bin/vitest run
```
