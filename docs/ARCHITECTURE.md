# FraudShield AI — Component 1 Architecture (v1.0)

## System Layers
1. **Layer 1 — React + TypeScript Frontend (`frontend/`)**: Vite + Tailwind CSS + Recharts SPA communicating exclusively via `/api/v1/*`, `/health/*`, and `/metrics`.
2. **Layer 2 — FastAPI Gateway (`backend/src/fraudshield/api/`)**: Versioned REST routes, Pydantic v2 strict validation, `X-Request-ID` correlation, RBAC (`analyst` vs `admin`), and sliding-window rate limiting.
3. **Layer 3 — Hybrid Detection Service (`backend/src/fraudshield/services/`)**:
   - `FeatureEngineeringService`: Shares canonical feature math with `ml/features.py` (zero training-serving skew).
   - `SupervisedMLService`: Calibrated `RandomForestClassifier` + `HistGradientBoostingClassifier` ensemble with SHA-256 checksum verification.
   - `AnomalyDetectionService`: `IsolationForest` fitted on legitimate baseline transactions, normalized to `[0, 1]`.
   - `RuleEngineService`: Currency-aware deterministic rules, entity blocklist precedence, and immutable `rule_audit_log`.
4. **Layer 4 — Decision Engine (`hybrid_service.py`)**: Validation-calibrated score fusion `R = w_s * S + w_a * A + w_e * E` + authorized hard overrides -> `APPROVE` / `REVIEW` / `BLOCK`.
5. **Layer 5 — Data Infrastructure (`models/`, `repositories/`, `workers/`)**:
   - `LOCAL_MODE=true`: SQLite + `InMemoryCacheRepository` (TTL idempotency, sliding velocity, queue + DLQ) + in-process `AuditWorker`.
   - `LOCAL_MODE=false`: PostgreSQL + `RedisCacheRepository` (atomic Lua velocity, `SET NX EX` idempotency, Redis Streams consumer group + `stream:fraudshield:audit:dlq`) + standalone `AuditWorker` container.
6. **Layer 6 — Monitoring & Audit**: `/health/live`, `/health/ready`, `/metrics`, `model_card.json` (separated Public vs Synthetic evaluation), and model version promotion/rollback.
