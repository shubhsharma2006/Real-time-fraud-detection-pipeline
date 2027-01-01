# FraudShield AI — Enterprise Hybrid Financial Fraud Detection Platform

[![FraudShield AI CI](https://github.com/shubhsharma2006/Real-time-fraud-detection-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/shubhsharma2006/Real-time-fraud-detection-pipeline/actions/workflows/ci.yml)

An enterprise-oriented, distributed financial fraud detection platform implementing all **6 core capabilities** — **Hybrid ML Fraud Detection**, **Real-Time Transaction Intelligence**, **Explainable AI (SHAP)**, **Graph-Based Fraud Detection**, **Fraud Investigation Centre**, and **MLOps & Model Monitoring** — backed by FastAPI, PostgreSQL/SQLite, Redis, Alembic, and a React + TypeScript console.

---

## Implemented Capabilities (Components 1 – 6)

| Component | Module / Layer | Key Capabilities |
| :--- | :--- | :--- |
| **1. Hybrid ML Detection** | `ml/`, `services/hybrid_service.py` | Calibrated `RandomForest` + `HistGradientBoosting` (`TimeSeriesSplit`), legitimate-only `IsolationForest`, currency-aware `RuleEngineService` with blocklist precedence, shared `compute_hybrid_scores()` fusion, and `POST /api/v1/detect/raw` (`raw_payment_v1`). |
| **1.1. Production Hardening** | `core/`, `alembic/`, `workers/` | Alembic migrations (`0001`–`0009`), graceful Redis degradation (DB idempotency & sync audit fallback), admin DLQ replay (`/api/v1/admin/dlq`), JWT + 3-role RBAC (`admin`, `analyst`, `viewer`), fail-closed production secret checks, and multi-replica state sync. |
| **2. Real-Time Intelligence** | `alert_service.py`, `outbox_publisher.py`, `stream.py` | Decoupled async alerting via `AuditWorker`, bounded `ZSET` device/IP fan-out with trusted allowlists, alert burst grouping (`OPEN` window aggregation), transactional outbox (`FOR UPDATE SKIP LOCKED`, `MAX_ATTEMPTS=5`), and shared SSE broadcaster (`/api/v1/stream/events` with `Last-Event-ID` replay). |
| **3. Explainable AI (SHAP)** | `explainer_service.py`, `explain.py`, `ShapWaterfall.tsx` | Pre-initialized `shap.TreeExplainer` for RF + HistGB, `RobustScaler` anomaly deviations, human-readable reason codes, async pre-computation for `REVIEW`/`BLOCK` (`0006_transaction_explanations`), side-effect-free `POST /api/v1/explain`, and interactive waterfall UI. |
| **4. Graph Fraud Detection** | `graph_repo.py`, `graph_service.py`, `GraphExplorer.tsx` | Directed `entity_edges` (`0007_entity_graph`), bounded 2-hop BFS ring detection (`TRUSTED_SHARED_IPS` allowlist-aware) fused into `HybridDetectionService`, `/api/v1/graph/entity/...`, `/api/v1/graph/rings`, `/metrics/prometheus`, and radial SVG Graph Explorer. |
| **5. Investigation Centre** | `case_repo.py`, `cases.py`, `InvestigationCentre.tsx` | `investigation_cases`, `case_alerts`, `case_notes`, and immutable `case_audit_log` (`0008_investigation_cases`), `OPEN → IN_REVIEW → ESCALATED → CLOSED` workflow with `CONFIRMED_FRAUD` / `FALSE_POSITIVE` / `INCONCLUSIVE` dispositions, and one-click **Create Case** from Live Monitor alerts. |
| **6. MLOps & Monitoring** | `monitor_drift.py`, `retrain_from_cases.py`, `ModelAnalytics.tsx` | Population Stability Index (`PSI`) feature drift (`GET /api/v1/models/{version}/drift`), Champion vs. Challenger promotion gate (`GET /api/v1/models/compare`), closed-loop retraining (`POST /api/v1/models/retrain`), SHA-256 artifact registry & rollback, and Component 5 feedback counts. |
| **Enterprise v2 Capabilities** | `enterprise_v2_repo.py`, `webhooks.py`, `RuleAdmin.tsx` | **Shadow Mode** (`POST /api/v1/models/{v}/shadow`, `/shadow/report`), **Dynamic 3DS Step-Up Challenge** (`CHALLENGE` + `/detect/challenges/{id}/verify`), **Rule Backtesting** (`POST /api/v1/rules/simulate` + UI preview), **Dollar-Weighted Metrics & Chargeback Webhooks** (`POST /api/v1/webhooks/chargeback`), and **ATO Signals** (`is_vpn_or_proxy`, `device_age_hours`, `impossible_travel_kmh`). |

---

## Architecture Overview

```text
React + TypeScript Console (Nginx / Vite)
   │  JWT Bearer Auth + SSE (/api/v1/stream/events)
   ▼
FastAPI Gateway (backend/src/fraudshield/api/v1/)
   ├── /detect, /detect/batch, /detect/raw ──► HybridDetectionService (ML + Anomaly + Rules + Graph + Shadow + 3DS)
   ├── /transactions/{id}/explain, /explain ─► ExplainerService (SHAP TreeExplainer + Anomaly Drivers)
   ├── /graph/entity/..., /graph/rings       ─► GraphService (2-hop BFS on entity_edges)
   ├── /cases, /webhooks/chargeback          ─► CaseRepository & Chargeback Auto-Labeling (Feedback Loop)
   ├── /models/{v}/drift, /compare, /retrain ► MLOps PSI Drift, Challenger Gate & Closed-Loop Retraining
   └── /alerts, /rules/simulate, /stream/events, /metrics/prometheus
   │
   ├──► PostgreSQL / SQLite (Alembic 0001–0009)
   └──► Redis + AuditWorker + OutboxPublisher (idempotency, velocity, fan-out ZSET, DLQ, async SHAP & Graph)
```

---

## Observed ML Scores & Proof (Reproducible Artifacts)

All training splits are **strictly chronological (`70% train / 15% val / 15% test`)** with zero future leakage. `val` and `test` splits are **never downsampled or trained on**. Full JSON reports and SHA-256 manifests are committed under `artifacts/` for independent inspection.

### 1. Public PCA Benchmark (`artifacts/v1.0.0/model_card.json`)
- **Dataset**: Kaggle `mlg-ulb/creditcardfraud` (`284,807` rows, `492` frauds, `0.1727%` rate)
- **Held-out chronological test split**: `42,722` transactions, `52` frauds (`0.1217%` rate)
- **Fusion config**: `0.55 S + 0.25 A + 0.20 E` (`review = 0.25`, `block = 0.55`)

| Engine | ROC-AUC | PR-AUC | Brier | ECE | Recall @ Top 1% | Recall @ Top 5% | Block Precision (`0.55`) | Block Recall (`0.55`) | Block FPR (`0.55`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Logistic Regression (Baseline) | `0.98088` | `0.77349` | `0.02076` | `0.06026` | `82.69%` | `90.39%` | `4.62%` (`45 TP / 929 FP`) | `86.54%` | `0.021772` |
| Supervised Ensemble (`RF + HistGB`) | `0.95323` | `0.73610` | `0.00045` | `0.00034` | `82.69%` | `88.46%` | **`87.80%`** (`36 TP / 5 FP`) | `69.23%` | **`0.000117`** |
| Anomaly Detector (`IsolationForest`) | `0.93375` | `0.03255` | `0.05648` | `0.17995` | `48.08%` | `78.85%` | `2.33%` (`37 TP / 1,551 FP`) | `71.15%` | `0.036349` |
| **Hybrid ML Fusion (3-Engine)** | `0.94629` | `0.43528` | `0.00558` | `0.04662` | `78.85%` | `80.77%` | `18.88%` (`37 TP / 159 FP`) | `71.15%` | `0.003726` |

<details>
<summary>Public Temporal Drift Windows & OOD Synthetic Scenario Proof (<code>artifacts/v1.0.0/model_card.json</code>)</summary>

**Public Temporal Drift (`3` sequential test slices):**
- Window 1 (`n=14,240`, `30` frauds): `ROC-AUC = 0.95660`, `PR-AUC = 0.53416`, `Recall@1% = 76.67%`
- Window 2 (`n=14,241`, `11` frauds): `ROC-AUC = 0.96491`, `PR-AUC = 0.52160`, `Recall@1% = 90.91%`
- Window 3 (`n=14,241`, `11` frauds): `ROC-AUC = 0.89944`, `PR-AUC = 0.13064`, `Recall@1% = 54.55%`

**Out-of-Distribution Synthetic Scenarios (`test = 3,000`, `131` frauds — `41` known, `90` time-isolated zero-day):**
- `logistic_baseline`: `ROC-AUC = 0.73244`, `PR-AUC = 0.33489`, `Recall@1% = 16.79%`, `Recall@5% = 38.17%`
- `supervised_only`: `ROC-AUC = 0.84909`, `PR-AUC = 0.22446`, `Recall@1% = 9.16%`, `Recall@5% = 30.53%`
- `anomaly_only`: `ROC-AUC = 0.92257`, `PR-AUC = 0.61787`, `Recall@1% = 20.61%`, `Recall@5% = 63.36%`
- **`hybrid_ml_fusion`**: **`ROC-AUC = 0.92780`**, **`PR-AUC = 0.62644`**, `Recall@1% = 20.61%`, `Recall@5% = 64.12%`
  - Known-pattern slice (`41` frauds): `ROC-AUC = 0.88181`, `PR-AUC = 0.34833`, `Recall@1% = 34.15%`, `Recall@5% = 53.66%`
  - Zero-day only slice (`90` frauds): `ROC-AUC = 0.94875`, `PR-AUC = 0.62865`, `Recall@1% = 27.78%`, `Recall@5% = 73.33%`

</details>

### 2. Non-PCA Raw-Payment Pipeline (`artifacts/raw_payment_v1/` & `artifacts/raw_payment_ablation/`)
- **Dataset**: Full `6,362,620`-row **PaySim** (`ealaxi/paysim1`) mapped to `14` strictly causal payment-gateway features (`RAW_FEATURE_ORDER`, schema hash `62807f57cc0f566a`).
- **Train split**: Chronological first 70% downsampled (`185,793` rows, `3,643` frauds); **`val` (`954,393` rows, `562` frauds) and `test` (`954,393` rows, `4,008` frauds) are 100% un-sampled**.

| Run & Engine | ROC-AUC | PR-AUC | Brier | ECE | Recall @ Top 1% | Recall @ Top 5% | Block Precision / Recall / FPR |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`raw_payment_v1`** — Logistic Baseline | `0.99711` | `0.76988` | `0.02392` | `0.04367` | `90.34%` | `99.65%` | `13.95%` / `99.53%` / `0.025881` (`0.65`) |
| **`raw_payment_v1`** — Supervised (`RF + HistGB`) | `0.99876` | `0.99739` | `0.00002` | `0.00005` | `99.75%` | `99.75%` | `99.92%` / `99.63%` / `0.000003` (`0.65`) |
| **`raw_payment_v1`** — **Hybrid ML Fusion** | **`0.99996`** | **`0.99839`** | `0.00263` | `0.03876` | **`99.98%`** | **`99.98%`** | **`99.97%` (`3,992 TP / 1 FP`)** / **`99.60%`** / `0.000001` (`0.65`) |
| **`raw_payment_ablation`** — Logistic Baseline *(no balance features)* | `0.92521` | `0.15969` | `0.11640` | `0.21773` | `31.69%` | `61.78%` | `1.92%` / `86.48%` / `0.186507` (`0.45`) |
| **`raw_payment_ablation`** — **Hybrid ML Fusion** *(no balance features)* | **`0.93348`** | **`0.47896`** | `0.00569` | `0.03661` | **`65.10%`** | **`82.91%`** | **`48.70%` (`1,973 TP / 2,078 FP`)** / `49.23%` / `0.002186` (`0.45`) |

<details>
<summary>PaySim 3-Window Temporal Drift Proof (<code>raw_payment_v1</code> &amp; <code>raw_payment_ablation</code>)</summary>

**`raw_payment_v1` (`n=318,131` per test window):**
- Window 1 (`244` frauds): `ROC-AUC = 0.99999`, `PR-AUC = 0.99691`, `Recall@1% = 100.0%`
- Window 2 (`1,010` frauds): `ROC-AUC = 0.99999`, `PR-AUC = 0.99893`, `Recall@1% = 100.0%`
- Window 3 (`2,754` frauds): `ROC-AUC = 0.99994`, `PR-AUC = 0.99861`, `Recall@1% = 99.60%`

**`raw_payment_ablation` (`n=318,131` per test window, without balance-drain features):**
- Window 1 (`244` frauds): `ROC-AUC = 0.93740`, `PR-AUC = 0.41574`, `Recall@1% = 78.69%`
- Window 2 (`1,010` frauds): `ROC-AUC = 0.94166`, `PR-AUC = 0.49705`, `Recall@1% = 70.79%`
- Window 3 (`2,754` frauds): `ROC-AUC = 0.92649`, `PR-AUC = 0.53723`, `Recall@1% = 56.68%`

</details>

> **Honest Ablation Note:** PaySim fraudsters almost always drain the full origin balance (`amount_to_balance_ratio`, `balance_zeroed_out`), explaining the `0.99839` PR-AUC on `raw_payment_v1`. The `raw_payment_ablation` run (`0.47896` PR-AUC vs. `0.15969` Logistic baseline) isolates purely behavioral, velocity, and payment-method signal.

---

## System Performance & Verification Proof

### Observed Latency & Throughput Benchmarks (Separated Configurations)
- **Sequential In-Process ASGI (`1` client, `100` requests, `LOCAL_MODE=true`, `n_jobs=1`)**: `p50 = 96.12 ms`, `p95 = 145.40 ms`, `p99 = 183.47 ms`, `9.9 req/s`.
- **Concurrent Dockerized Stack (`1` Uvicorn worker + Postgres + Redis + async workers, `30` requests/level)**:
  - `concurrency=5`: `p50 = 321.88 ms`, `p95 = 375.97 ms`, `15.03 req/s`, `0` errors, `0` degraded
  - `concurrency=15`: `p50 = 925.91 ms`, `p95 = 1275.54 ms`, `15.02 req/s`, `0` errors, `0` degraded
  - `concurrency=30`: `p50 = 1712.63 ms`, `p95 = 1793.68 ms`, `16.57 req/s`, `0` errors, `0` degraded

### Automated Test & CI Verification
- **Backend & ML Suite** (`.venv/bin/pytest -v`): **50 passed, 0 failed** (`58.68s`) covering Components `1`–`6`, Enterprise v2, Alembic `0001`–`0009`, RBAC, Redis outage degradation, DLQ replay, SSE replay, TreeSHAP, graph rings, investigation cases, closed-loop retraining, shadow mode, 3DS challenges, rule backtesting, chargeback webhooks, PSI drift, and challenger gate.
- **Frontend Production Build** (`npm --prefix frontend run build`): **`tsc -b && vite build` passed** (`2.08s`).
- **Frontend Unit Tests** (`cd frontend && ./node_modules/.bin/vitest run`): **8 passed, 0 failed** (`1.86s`).
- **GitHub Actions CI**: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs backend/ML `pytest` and frontend `build` + `vitest` on every push and PR.

---

## Project Structure
```text
├── .github/workflows/   # ci.yml (automated backend/ML pytest + frontend build & Vitest)
├── ml/                  # PCA & non-PCA raw-payment trainers, PSI drift monitor, calibration, evaluation
├── artifacts/           # Committed model_card.json, fusion_config.json, baseline_histograms.json (no .joblib binaries)
├── backend/
│   ├── alembic/         # Database migrations (0001_initial_schema -> 0009_enterprise_v2_signals)
│   ├── src/fraudshield/ # FastAPI gateway, core/RBAC, schemas, ORM models, repos, services, workers
│   └── tests/           # Unit & integration tests (50 tests)
├── frontend/            # React + TypeScript + Vite + Tailwind + Recharts SPA (8 Vitest tests)
├── simulator/           # Stream producer, sequential ASGI benchmark, concurrent load tester
└── infrastructure/      # Dockerfiles (auto-trains artifacts if missing), nginx.conf, docker-compose.yml
```

---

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

# 5. Reproduce automated verification
.venv/bin/pytest -v
npm --prefix frontend run build
cd frontend && ./node_modules/.bin/vitest run
```
