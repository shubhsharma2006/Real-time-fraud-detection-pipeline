"""Repository for shared multi-replica system_state (rules_version & active_model_version)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.user import SystemStateRecord


class SystemStateRepository:
    """Persists and reads monotonic state versions shared across API replicas."""

    def __init__(self, session_factory: sessionmaker[Session], default_model_version: str = "v1.0.0") -> None:
        self._session_factory = session_factory
        self._ensure_row(default_model_version)

    def _ensure_row(self, default_model_version: str) -> None:
        with self._session_factory() as session:
            row = session.get(SystemStateRecord, 1)
            if row is None:
                session.add(
                    SystemStateRecord(
                        id=1,
                        rules_version=1,
                        active_model_version=default_model_version,
                        updated_at=datetime.now(timezone.utc),
                    )
                )
                session.commit()

    def get_state(self) -> tuple[int, str]:
        with self._session_factory() as session:
            row = session.get(SystemStateRecord, 1)
            if row is None:
                return 1, "v1.0.0"
            return int(row.rules_version), row.active_model_version

    def bump_rules_version(self) -> int:
        with self._session_factory() as session:
            row = session.get(SystemStateRecord, 1)
            if row is None:
                row = SystemStateRecord(id=1, rules_version=2, active_model_version="v1.0.0")
                session.add(row)
            else:
                row.rules_version += 1
                row.updated_at = datetime.now(timezone.utc)
            session.commit()
            return int(row.rules_version)

    def set_active_model_version(self, version: str) -> str:
        with self._session_factory() as session:
            row = session.get(SystemStateRecord, 1)
            if row is None:
                row = SystemStateRecord(id=1, rules_version=1, active_model_version=version)
                session.add(row)
            else:
                row.active_model_version = version
                row.updated_at = datetime.now(timezone.utc)
            session.commit()
            return version
