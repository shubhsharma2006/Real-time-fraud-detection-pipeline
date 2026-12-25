"""Environment-driven application settings using Pydantic BaseSettings."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized configuration for API, ML artifacts, security, and storage."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "FraudShield AI"
    APP_VERSION: str = "1.0.0"
    APP_ENV: str = "development"
    LOCAL_MODE: bool = True

    # Storage & Cache
    DATABASE_URL: str = "postgresql+psycopg://fraudshield:fraudshield@localhost:5432/fraudshield"
    REDIS_URL: str = "redis://localhost:6379/0"
    LOCAL_DB_PATH: str = "fraudshield_local.db"

    # Security & RBAC
    API_KEY_ANALYST: str = "dev-analyst-key-change-me"
    API_KEY_ADMIN: str = "dev-admin-key-change-me"
    JWT_SECRET_KEY: str = "dev-jwt-secret-change-in-production-32chars"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 60
    BOOTSTRAP_ADMIN_PASSWORD: str = "Admin@FraudShield1"
    BOOTSTRAP_ANALYST_PASSWORD: str = "Analyst@FraudShield1"
    BOOTSTRAP_VIEWER_PASSWORD: str = "Viewer@FraudShield1"
    RATE_LIMIT_PER_MINUTE: int = 120
    ADMIN_RATE_LIMIT_PER_MINUTE: int = 30

    # ML Artifacts
    ARTIFACTS_DIR: Path = Path("artifacts")
    ACTIVE_MODEL_VERSION: str = "v1.0.0"
    VERIFY_ARTIFACT_CHECKSUMS: bool = True

    # Velocity & Idempotency
    VELOCITY_WINDOW_SECONDS: int = 300
    IDEMPOTENCY_TTL_SECONDS: int = 86_400

    # Component 2: Alerting & SSE
    ALERT_COOLDOWN_SECONDS: int = 300
    TRUSTED_SHARED_IPS: list[str] = ["127.0.0.1"]
    TRUSTED_SHARED_DEVICES: list[str] = []
    MAX_SSE_CONNECTIONS: int = 100

    @model_validator(mode="after")
    def validate_production_secrets(self) -> Settings:
        """Fail closed in production if development default credentials are still configured."""
        if self.APP_ENV.lower() == "production":
            if self.JWT_SECRET_KEY == "dev-jwt-secret-change-in-production-32chars" or len(self.JWT_SECRET_KEY) < 32:
                raise ValueError("Production requires a custom JWT_SECRET_KEY (>= 32 chars).")
            if "change-me" in self.API_KEY_ANALYST or "change-me" in self.API_KEY_ADMIN:
                raise ValueError("Production requires custom API_KEY_ANALYST and API_KEY_ADMIN.")
            if self.BOOTSTRAP_ADMIN_PASSWORD == "Admin@FraudShield1":
                raise ValueError("Production requires a custom BOOTSTRAP_ADMIN_PASSWORD.")
            if not self.LOCAL_MODE and "fraudshield:fraudshield@" in self.DATABASE_URL:
                raise ValueError("Production requires non-default DATABASE_URL credentials.")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
