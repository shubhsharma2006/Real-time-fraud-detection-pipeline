"""SQLAlchemy repository for fraud rules, audit log, and entity blocklist."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.rule import (
    EntityBlocklistRecord,
    FraudRuleRecord,
    RuleAuditLogRecord,
)
from fraudshield.schemas.rule import (
    BlocklistResponse,
    RuleAuditResponse,
    RuleResponse,
)


class RuleRepository:
    """Persists rules, immutable rule audit entries, and entity blocklists."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def seed_defaults_if_empty(self, defaults: list[RuleResponse]) -> None:
        with self._session_factory() as session:
            existing = session.scalars(select(FraudRuleRecord).limit(1)).first()
            if existing is not None:
                return
            for r in defaults:
                session.add(
                    FraudRuleRecord(
                        rule_id=r.rule_id,
                        name=r.name,
                        description=r.description,
                        condition_type=r.condition_type,
                        threshold=r.threshold,
                        extra_param=r.extra_param,
                        risk_weight=r.risk_weight,
                        action=r.action,
                        allow_override=r.allow_override,
                        priority=r.priority,
                        enabled=r.enabled,
                        updated_at=r.updated_at,
                    )
                )
            session.commit()

    def list_rules(self) -> list[RuleResponse]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(FraudRuleRecord).order_by(FraudRuleRecord.priority.asc())
            ).all()
            return [
                RuleResponse(
                    rule_id=r.rule_id,
                    name=r.name,
                    description=r.description,
                    condition_type=r.condition_type,  # type: ignore[arg-type]
                    threshold=r.threshold,
                    extra_param=r.extra_param,
                    risk_weight=r.risk_weight,
                    action=r.action,  # type: ignore[arg-type]
                    allow_override=r.allow_override,
                    priority=r.priority,
                    enabled=r.enabled,
                    updated_at=r.updated_at,
                )
                for r in rows
            ]

    def get_rule(self, rule_id: str) -> RuleResponse | None:
        with self._session_factory() as session:
            r = session.get(FraudRuleRecord, rule_id)
            if r is None:
                return None
            return RuleResponse(
                rule_id=r.rule_id,
                name=r.name,
                description=r.description,
                condition_type=r.condition_type,  # type: ignore[arg-type]
                threshold=r.threshold,
                extra_param=r.extra_param,
                risk_weight=r.risk_weight,
                action=r.action,  # type: ignore[arg-type]
                allow_override=r.allow_override,
                priority=r.priority,
                enabled=r.enabled,
                updated_at=r.updated_at,
            )

    def upsert_rule(self, rule: RuleResponse) -> None:
        with self._session_factory() as session:
            rec = session.get(FraudRuleRecord, rule.rule_id)
            if rec is None:
                rec = FraudRuleRecord(rule_id=rule.rule_id)
                session.add(rec)
            rec.name = rule.name
            rec.description = rule.description
            rec.condition_type = rule.condition_type
            rec.threshold = rule.threshold
            rec.extra_param = rule.extra_param
            rec.risk_weight = rule.risk_weight
            rec.action = rule.action
            rec.allow_override = rule.allow_override
            rec.priority = rule.priority
            rec.enabled = rule.enabled
            rec.updated_at = rule.updated_at
            session.commit()

    def delete_rule(self, rule_id: str) -> bool:
        with self._session_factory() as session:
            rec = session.get(FraudRuleRecord, rule_id)
            if rec is None:
                return False
            session.delete(rec)
            session.commit()
            return True

    def add_audit(self, entry: RuleAuditResponse) -> None:
        with self._session_factory() as session:
            session.add(
                RuleAuditLogRecord(
                    audit_id=entry.audit_id,
                    rule_id=entry.rule_id,
                    actor=entry.actor,
                    operation=entry.operation,
                    before_json=json.dumps(entry.before_state) if entry.before_state else None,
                    after_json=json.dumps(entry.after_state) if entry.after_state else None,
                    timestamp=entry.timestamp,
                )
            )
            session.commit()

    def list_audit(self, limit: int = 100) -> list[RuleAuditResponse]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(RuleAuditLogRecord)
                .order_by(RuleAuditLogRecord.timestamp.desc())
                .limit(limit)
            ).all()
            return [
                RuleAuditResponse(
                    audit_id=r.audit_id,
                    rule_id=r.rule_id,
                    actor=r.actor,
                    operation=r.operation,
                    before_state=json.loads(r.before_json) if r.before_json else None,
                    after_state=json.loads(r.after_json) if r.after_json else None,
                    timestamp=r.timestamp,
                )
                for r in rows
            ]

    def add_blocklist(self, entry: BlocklistResponse) -> None:
        with self._session_factory() as session:
            existing = session.scalars(
                select(EntityBlocklistRecord).where(
                    EntityBlocklistRecord.entity_type == entry.entity_type,
                    EntityBlocklistRecord.entity_value == entry.entity_value,
                )
            ).first()
            if existing is None:
                session.add(
                    EntityBlocklistRecord(
                        entity_type=entry.entity_type,
                        entity_value=entry.entity_value,
                        reason=entry.reason,
                        created_by=entry.created_by,
                        created_at=entry.created_at,
                    )
                )
            else:
                existing.reason = entry.reason
                existing.created_by = entry.created_by
                existing.created_at = entry.created_at
            session.commit()

    def list_blocklist(self) -> list[BlocklistResponse]:
        with self._session_factory() as session:
            rows = session.scalars(select(EntityBlocklistRecord)).all()
            return [
                BlocklistResponse(
                    entity_type=r.entity_type,
                    entity_value=r.entity_value,
                    reason=r.reason,
                    created_by=r.created_by,
                    created_at=r.created_at,
                )
                for r in rows
            ]
