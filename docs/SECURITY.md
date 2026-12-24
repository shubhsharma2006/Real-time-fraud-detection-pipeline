# FraudShield AI — Security & Reliability Model (Component 1.1)

## Authentication & RBAC
- **JWT Authentication (`PyJWT`, HS256)**:
  - `POST /api/v1/auth/login`: Verifies `bcrypt` password hashes in the `users` table and issues signed JWTs (`sub`, `role`, `jti`, `iat`, `exp`).
  - `POST /api/v1/auth/logout`: Revokes the token's `jti` in Redis (or in-memory store in `LOCAL_MODE=true`) until expiration.
  - **Roles**:
    - `viewer`: Read-only access to `/api/v1/transactions`, `/api/v1/rules`, `/api/v1/models`, `/metrics`.
    - `analyst`: `viewer` permissions + `POST /api/v1/detect` and `/api/v1/detect/batch`.
    - `admin`: `analyst` permissions + rule/blocklist mutations, model promotion/rollback, and `/api/v1/admin/dlq*` (protected by stricter `ADMIN_RATE_LIMIT_PER_MINUTE`).
- **Frontend**: Never embeds admin API keys; users authenticate via `/api/v1/auth/login` and send `Authorization: Bearer <jwt>`.
- **Machine-to-Machine**: `X-API-Key` remains supported for automated producers (`simulator/stream_producer.py`).

## Multi-Replica State & Resilience
- **Shared Rate Limiting**: Atomic Redis Lua sliding-window limiter (`rl:<bucket>:<client>`) across replicas, with in-process fallback if Redis is unreachable.
- **Rule & Model Sync**: `system_state` (`rules_version`, `active_model_version`) + Redis Pub/Sub (`fraudshield:sync`) keeps rules, blocklists, and active models synchronized across API replicas.
- **Graceful Redis Degradation**: If Redis is down, `/api/v1/detect` falls back to DB idempotency lookup, sets `velocity_available=False` + `degraded=True`, and writes audit records synchronously to PostgreSQL.
- **Artifact Integrity**: SHA-256 checksums in `model_card.json` are verified before loading any `.joblib` model.
