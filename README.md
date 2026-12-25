# FraudShield AI — Hybrid Financial Fraud Detection Platform (Components 1, 1.1 & 2)

An enterprise-oriented, distributed MVP for real-time financial fraud detection and transaction intelligence combining **Hybrid ML Fraud Detection**, **Real-Time Alerting & SSE Streaming**, and a **React + TypeScript Investigation Console**.

## Implemented Capabilities
- **Component 1 — Hybrid ML Fraud Detection**:
  - `SupervisedMLService` — Calibrated `RandomForestClassifier` + `HistGradientBoostingClassifier` ensemble with SHA-256 artifact verification.
  - `AnomalyDetectionService` — `IsolationForest` trained strictly on legitimate transactions to flag zero-day / out-of-distribution behavior.
  - `RuleEngineService` — Priority-ordered, currency-aware deterministic rules with blocklist precedence, RBAC-gated overrides, and immutable `rule_audit_log`.
  - `HybridDetectionService` — Validation-calibrated score fusion (`APPROVE` / `REVIEW` / `BLOCK`), idempotency keys, sliding-window velocity counters, and async audit queueing.
- **Component 1.1 — Production-Readiness Hardening**:
  - Versioned **Alembic** database migrations (`0001`–`0005`) supporting PostgreSQL (`LOCAL_MODE=false`) and SQLite (`LOCAL_MODE=true`).
  - **Graceful Redis Degradation** — DB idempotency fallback, explicit `velocity_available=False` + `degraded=True` flag, and synchronous DB audit persistence when Redis is unreachable.
  - **Controlled DLQ Replay** — Admin-only `/api/v1/admin/dlq` & `/api/v1/admin/dlq/replay` with schema validation and `dlq_replay_audit`.
  - **JWT + 3-Role RBAC** (`admin`, `analyst`, `viewer`), token revocation (`jti`), and multi-replica state sync (`system_state` + Redis Pub/Sub + shared Lua rate limiter).
- **Component 2 — Real-Time Transaction Intelligence**:
  - **Async Alerting Engine** — Decoupled from `/api/v1/detect` hot path via `AuditWorker`, evaluating high-risk scores, velocity spikes, and bounded sliding-window `ZSET` device/IP fan-out (with trusted IP/device allowlists).
  - **Alert Burst Grouping** — Groups repeated `OPEN` alerts within `ALERT_COOLDOWN_SECONDS` (`occurrence_count`, `first_seen_at`, `last_seen_at`, preserved `transaction_ids`) while keeping `ACKNOWLEDGED`/`RESOLVED` alerts immutable.
  - **Transactional Outbox & Redis Streams** — Atomic `alerts` + `event_outbox` commits drained by `OutboxPublisher` (`SELECT ... FOR UPDATE SKIP LOCKED`, `MAX_ATTEMPTS=5` dead-lettering).
  - **Shared SSE Broadcaster (`/api/v1/stream/events`)** — Single tailer fanning out to bounded client queues (`MAX_SSE_CONNECTIONS`), `Authorization: Bearer <jwt>` auth, `Last-Event-ID` replay, and DB outbox fallback.
  - **React + TypeScript Console (`frontend/`)**: JWT Login, Live Intelligence Monitor (SSE feed, severity/status filters, atomic Acknowledge/Resolve), Transaction Tester, Rule Administration, Transaction Explorer, and Model Analytics.

## Project Structure
```text
├── ml/                  # Shared features, data audit & loader, trainers, fusion calibration, evaluation
├── artifacts/v1.0.0/    # Versioned models, fusion_config.json, feature_stats.json, model_card.json
├── backend/
│   ├── alembic/         # Database migrations (0001_initial_schema -> 0005_alert_grouping)
│   ├── src/fraudshield/ # FastAPI gateway, core/RBAC, schemas, ORM models, repos, services, workers
│   └── tests/           # Unit & integration tests (32 tests)
├── frontend/            # React + TypeScript + Vite + Tailwind + Recharts SPA (4 Vitest tests)
├── simulator/           # Stream producer, sequential ASGI benchmark, concurrent load tester
├── infrastructure/      # Dockerfiles, nginx.conf (unbuffered SSE proxy), docker-compose.yml
└── docs/                # ARCHITECTURE.md & SECURITY.md
```

## Observed ML Performance (`artifacts/v1.0.0/model_card.json`)
Trained on the chronological `70/15/15` split of Kaggle `mlg-ulb/creditcardfraud` (`284,807` rows, `492` frauds, `0.173%` fraud rate):

### Public Baseline (`test = 42,722`, `52` frauds)
| Engine | ROC-AUC | PR-AUC | Recall @ Top 1% | Precision (`0.55`) | Recall (`0.55`) | FPR (`0.55`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Logistic Regression (Baseline) | `0.98088` | `0.77349` | `82.7%` | `4.6%` | `86.5%` | `0.02177` |
| Supervised Ensemble (`RF + HistGB`) | `0.96515` | `0.75815` | `84.6%` | `92.3%` | `69.2%` | `0.00007` |
| Anomaly Detector (`IsolationForest`) | `0.93375` | `0.03255` | `48.1%` | `2.3%` | `71.2%` | `0.03635` |
| **Hybrid ML Fusion** | `0.94607` | `0.71320` | `76.9%` | **`94.4%`** | `65.4%` | **`0.00005`** |

### Out-of-Distribution Synthetic Scenarios (`test = 3,000`, `54` frauds)
| Engine | ROC-AUC | PR-AUC | Recall @ Top 1% | Recall @ Top 5% |
| :--- | :---: | :---: | :---: | :---: |
| Logistic Baseline | `0.85373` | `0.36812` | `25.9%` | `59.3%` |
| Supervised Ensemble | `0.88282` | `0.25880` | `16.7%` | `48.1%` |
| Anomaly Detector | `0.91520` | `0.37428` | `27.8%` | `63.0%` |
| **Hybrid ML Fusion** | **`0.91865`** | **`0.42460`** | **`31.5%`** | **`64.8%`** |

## Quick Start

### Distributed Stack (Docker Compose)
```bash
docker compose -f infrastructure/docker-compose.yml up -d --build
```
- **Frontend Console**: `http://127.0.0.1:5173` (development bootstrap accounts: `admin`, `analyst`, `viewer` — see `.env.example` / `config.py`)
- **API Docs**: `http://127.0.0.1:8001/docs`

### Local Development Mode
```bash
# 1. Train & audit models (optional: place creditcard.csv at data/raw/creditcard.csv)
.venv/bin/python -m ml.run_pipeline --version v1.0.0 --public-csv data/raw/creditcard.csv

# 2. Run database migrations & start FastAPI backend
.venv/bin/alembic -c backend/alembic.ini upgrade head
PYTHONPATH=.:backend/src .venv/bin/uvicorn fraudshield.main:app --host 127.0.0.1 --port 8001 --reload

# 3. Start React frontend
npm --prefix frontend run dev

# 4. Run stream producer, sequential benchmark, or concurrent load test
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
# Backend & ML tests (32 tests)
.venv/bin/pytest -v

# Frontend TypeScript build & Vitest (4 tests)
npm --prefix frontend run build
cd frontend && ./node_modules/.bin/vitest run
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/SECURITY.md](docs/SECURITY.md) for detailed layer and security documentation.
