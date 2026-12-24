# FraudShield AI — Hybrid Financial Fraud Detection Platform (Component 1, v1.0)

An enterprise-oriented, distributed MVP for real-time financial fraud detection combining **Supervised ML**, **Unsupervised Anomaly Detection**, and a **Currency-Aware Rule Engine**, backed by FastAPI, PostgreSQL/SQLite, Redis/in-memory cache, a reliable async audit worker with Dead-Letter Queue, and a React + TypeScript investigation console.

## Architecture Overview
- **Three Independent Detection Engines**:
  - `SupervisedMLService` — Calibrated `RandomForestClassifier` + `HistGradientBoostingClassifier` ensemble with SHA-256 artifact verification.
  - `AnomalyDetectionService` — `IsolationForest` trained strictly on legitimate transactions to flag zero-day / out-of-distribution behavior.
  - `RuleEngineService` — Priority-ordered, currency-aware deterministic rules with blocklist precedence, RBAC-gated overrides, and immutable `rule_audit_log`.
- **Hybrid Orchestration**: Validation-calibrated score fusion (`APPROVE` / `REVIEW` / `BLOCK`), idempotency keys, sliding-window velocity counters, and async audit queueing.
- **Distributed Infrastructure**: PostgreSQL + Redis (atomic Lua velocity, TTL idempotency, Redis Streams + `stream:fraudshield:audit:dlq`) + standalone worker, with `LOCAL_MODE=true` SQLite + in-memory fallback.
- **React + TypeScript Console (`frontend/`)**: Live Monitor, Transaction Tester, Rule Administration, Transaction Explorer, and Model Analytics.

## Project Structure
```text
├── ml/                  # Shared features, data audit & loader, trainers, fusion calibration, evaluation
├── artifacts/v1.0.0/    # Versioned models, fusion_config.json, feature_stats.json, model_card.json
├── backend/
│   ├── src/fraudshield/ # FastAPI gateway, core/RBAC, schemas, ORM models, repos, services, worker
│   └── tests/           # Unit & integration tests
├── frontend/            # React + TypeScript + Vite + Tailwind + Recharts SPA
├── simulator/           # Stream producer & ASGI latency benchmark
├── infrastructure/      # Dockerfiles, nginx.conf, docker-compose.yml
└── docs/                # System architecture documentation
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
- **Frontend Console**: `http://127.0.0.1:5173`
- **API Docs**: `http://127.0.0.1:8001/docs`

### Local Development Mode
```bash
# 1. Train & audit models (optional: place creditcard.csv at data/raw/creditcard.csv)
.venv/bin/python -m ml.run_pipeline --version v1.0.0 --public-csv data/raw/creditcard.csv

# 2. Start FastAPI backend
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
- **Concurrent Dockerized Stack (`1` Uvicorn worker + Postgres + Redis, `30` requests/level)**:
  - `concurrency=5`: `p50=314.65ms`, `p95=383.98ms`, `15.49 req/s`, `0` errors, `0` degraded
  - `concurrency=15`: `p50=860.20ms`, `p95=904.89ms`, `17.04 req/s`, `0` errors, `0` degraded
  - `concurrency=30`: `p50=1698.36ms`, `p95=1748.06ms`, `17.08 req/s`, `0` errors, `0` degraded

## Automated Verification
```bash
# Backend & ML tests (24 tests)
.venv/bin/pytest -v

# Frontend TypeScript build & Vitest (3 tests)
npm --prefix frontend run build
cd frontend && ./node_modules/.bin/vitest run
```

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/SECURITY.md](docs/SECURITY.md) for detailed layer and security documentation.
