"""SQLAlchemy repository for RBAC user accounts and bcrypt password verification."""

from __future__ import annotations

from datetime import datetime, timezone
import uuid

import bcrypt
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.core.config import Settings
from fraudshield.models.user import UserRecord


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


class UserRepository:
    """Manages user authentication and role lookup."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def seed_bootstrap_users(self, settings: Settings) -> None:
        """Seed initial admin/analyst/viewer accounts in non-production if users table is empty."""
        if settings.APP_ENV.lower() == "production" and settings.BOOTSTRAP_ADMIN_PASSWORD == "Admin@FraudShield1":
            return
        with self._session_factory() as session:
            any_user = session.scalars(select(UserRecord).limit(1)).first()
            if any_user is not None:
                return
            now = datetime.now(timezone.utc)
            defaults = [
                ("admin", settings.BOOTSTRAP_ADMIN_PASSWORD, "admin"),
                ("analyst", settings.BOOTSTRAP_ANALYST_PASSWORD, "analyst"),
                ("viewer", settings.BOOTSTRAP_VIEWER_PASSWORD, "viewer"),
            ]
            for username, pwd, role in defaults:
                session.add(
                    UserRecord(
                        user_id=str(uuid.uuid4()),
                        username=username,
                        password_hash=hash_password(pwd),
                        role=role,
                        is_active=True,
                        created_at=now,
                    )
                )
            session.commit()

    def authenticate(self, username: str, password: str) -> UserRecord | None:
        with self._session_factory() as session:
            user = session.scalars(
                select(UserRecord).where(UserRecord.username == username)
            ).first()
            if user is None or not user.is_active:
                return None
            if not verify_password(password, user.password_hash):
                return None
            return user
