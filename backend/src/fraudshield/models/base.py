"""SQLAlchemy declarative base and engine/session factory (SQLite local or PostgreSQL)."""

from __future__ import annotations

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from fraudshield.core.config import Settings


class Base(DeclarativeBase):
    """Base class for all FraudShield ORM models."""


def build_engine(settings: Settings) -> Engine:
    if settings.LOCAL_MODE:
        url = f"sqlite:///{settings.LOCAL_DB_PATH}"
        return create_engine(url, connect_args={"check_same_thread": False}, future=True)
    return create_engine(settings.DATABASE_URL, pool_pre_ping=True, future=True)


def init_db(engine: Engine) -> sessionmaker[Session]:
    """Create tables if they don't exist and return a session factory."""
    # Import models so metadata is populated before create_all
    from fraudshield.models import alert, audit, case, enterprise_v2, explanation, graph, model_registry, rule, transaction, user  # noqa: F401

    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
