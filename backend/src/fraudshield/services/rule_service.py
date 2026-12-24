"""Enterprise Rule Engine service: currency-aware rules, overrides, and audit history."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import threading
import uuid
from typing import Any

from fraudshield.core.exceptions import RuleNotFoundError, ValidationDomainError
from fraudshield.schemas.detection import TriggeredRuleDetail
from fraudshield.schemas.rule import (
    BlocklistCreate,
    BlocklistResponse,
    RuleAuditResponse,
    RuleCreate,
    RuleResponse,
    RuleUpdate,
)
from fraudshield.schemas.transaction import TransactionRequest


@dataclass
class RuleEvaluationResult:
    rule_score: float
    triggered_rules: list[TriggeredRuleDetail]
    override_decision: str | None = None
    override_rule_id: str | None = None


def _default_rules() -> list[RuleResponse]:
    now = datetime.now(timezone.utc)
    return [
        RuleResponse(
            rule_id="RULE_BLOCKLIST_ENTITY",
            name="Blocklisted Entity",
            description="Account, device, IP, or merchant is on the security blocklist.",
            condition_type="BLOCKLIST_ENTITY",
            threshold=1.0,
            risk_weight=1.0,
            action="FORCE_BLOCK",
            allow_override=True,
            priority=1,
            enabled=True,
            updated_at=now,
        ),
        RuleResponse(
            rule_id="RULE_HIGH_AMOUNT_USD",
            name="High Amount (USD Normalized)",
            description="Transaction amount exceeds $5,000 USD equivalent.",
            condition_type="AMOUNT_USD_GT",
            threshold=5000.0,
            risk_weight=0.40,
            action="SCORE_BOOST",
            allow_override=False,
            priority=10,
            enabled=True,
            updated_at=now,
        ),
        RuleResponse(
            rule_id="RULE_EXTREME_AMOUNT_REVIEW",
            name="Extreme Amount Escalation",
            description="Escalates transactions above $25,000 USD equivalent for mandatory review (never auto-blocks).",
            condition_type="AMOUNT_USD_GT",
            threshold=25000.0,
            risk_weight=0.55,
            action="FORCE_REVIEW",
            allow_override=True,
            priority=15,
            enabled=True,
            updated_at=now,
        ),
        RuleResponse(
            rule_id="RULE_ODD_HOUR_HIGH_AMT",
            name="Odd Hour High Amount",
            description="Transaction between 00:00-04:59 UTC-equivalent with amount > $1,500 USD.",
            condition_type="ODD_HOUR_AND_AMOUNT_GT",
            threshold=1500.0,
            extra_param=4.0,
            risk_weight=0.35,
            action="SCORE_BOOST",
            allow_override=False,
            priority=20,
            enabled=True,
            updated_at=now,
        ),
        RuleResponse(
            rule_id="RULE_VELOCITY_SPIKE",
            name="5-Minute Velocity Spike",
            description="More than 5 transactions from the same account or device within 5 minutes.",
            condition_type="VELOCITY_COUNT_GT",
            threshold=5.0,
            extra_param=300.0,
            risk_weight=0.45,
            action="SCORE_BOOST",
            allow_override=False,
            priority=25,
            enabled=True,
            updated_at=now,
        ),
    ]


class RuleEngineService:
    """Engine C: Configurable deterministic rules with safe override controls and audit trail."""

    def __init__(
        self,
        rule_repo: Any | None = None,
        state_repo: Any | None = None,
        cache_repo: Any | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._rule_repo = rule_repo
        self._state_repo = state_repo
        self._cache_repo = cache_repo
        self._local_rules_version: int = 1
        if self._rule_repo is not None:
            self._rule_repo.seed_defaults_if_empty(_default_rules())
            self._reload_from_repo_locked()
        else:
            self._rules = {r.rule_id: r for r in _default_rules()}
            self._blocklist = {}
            self._audit_log = []

    def _reload_from_repo_locked(self) -> None:
        self._rules = {r.rule_id: r for r in self._rule_repo.list_rules()}
        self._blocklist = {
            (b.entity_type, b.entity_value): b for b in self._rule_repo.list_blocklist()
        }
        self._audit_log = list(reversed(self._rule_repo.list_audit()))
        if self._state_repo is not None:
            self._local_rules_version, _ = self._state_repo.get_state()

    def sync_if_stale(self) -> None:
        """Reload rules/blocklist from DB if another replica bumped rules_version."""
        if self._rule_repo is None or self._state_repo is None:
            return
        remote_ver, _ = self._state_repo.get_state()
        if remote_ver != self._local_rules_version:
            with self._lock:
                self._reload_from_repo_locked()

    def _notify_mutation(self) -> None:
        if self._state_repo is not None:
            new_ver = self._state_repo.bump_rules_version()
            self._local_rules_version = new_ver
            if self._cache_repo is not None:
                try:
                    self._cache_repo.publish_sync("rules", str(new_ver))
                except Exception:
                    pass

    def list_rules(self) -> list[RuleResponse]:
        self.sync_if_stale()
        with self._lock:
            return sorted(self._rules.values(), key=lambda r: r.priority)

    def create_rule(self, payload: RuleCreate, actor: str) -> RuleResponse:
        with self._lock:
            if payload.rule_id in self._rules:
                raise ValidationDomainError(f"Rule '{payload.rule_id}' already exists.")
            if payload.action in ("FORCE_BLOCK", "FORCE_APPROVE") and not payload.allow_override:
                raise ValidationDomainError(
                    "Hard override actions (FORCE_BLOCK/FORCE_APPROVE) require allow_override=True."
                )
            now = datetime.now(timezone.utc)
            rule = RuleResponse(**payload.model_dump(), updated_at=now)
            self._rules[rule.rule_id] = rule
            if self._rule_repo is not None:
                self._rule_repo.upsert_rule(rule)
            self._record_audit(rule.rule_id, actor, "CREATE", None, rule.model_dump(mode="json"))
            self._notify_mutation()
            return rule

    def update_rule(self, rule_id: str, payload: RuleUpdate, actor: str) -> RuleResponse:
        with self._lock:
            existing = self._rules.get(rule_id)
            if not existing:
                raise RuleNotFoundError(f"Rule '{rule_id}' not found.")

            before = existing.model_dump(mode="json")
            updated_data = existing.model_dump()
            for k, v in payload.model_dump(exclude_unset=True).items():
                updated_data[k] = v

            if updated_data["action"] in ("FORCE_BLOCK", "FORCE_APPROVE") and not updated_data["allow_override"]:
                raise ValidationDomainError(
                    "Hard override actions (FORCE_BLOCK/FORCE_APPROVE) require allow_override=True."
                )

            updated_data["updated_at"] = datetime.now(timezone.utc)
            updated = RuleResponse(**updated_data)
            self._rules[rule_id] = updated
            if self._rule_repo is not None:
                self._rule_repo.upsert_rule(updated)
            self._record_audit(rule_id, actor, "UPDATE", before, updated.model_dump(mode="json"))
            self._notify_mutation()
            return updated

    def delete_rule(self, rule_id: str, actor: str) -> None:
        with self._lock:
            existing = self._rules.pop(rule_id, None)
            if not existing:
                raise RuleNotFoundError(f"Rule '{rule_id}' not found.")
            if self._rule_repo is not None:
                self._rule_repo.delete_rule(rule_id)
            self._record_audit(rule_id, actor, "DELETE", existing.model_dump(mode="json"), None)
            self._notify_mutation()

    def add_blocklist(self, payload: BlocklistCreate, actor: str) -> BlocklistResponse:
        with self._lock:
            entry = BlocklistResponse(
                entity_type=payload.entity_type,
                entity_value=payload.entity_value,
                reason=payload.reason,
                created_by=actor,
                created_at=datetime.now(timezone.utc),
            )
            self._blocklist[(payload.entity_type, payload.entity_value)] = entry
            if self._rule_repo is not None:
                self._rule_repo.add_blocklist(entry)
            self._notify_mutation()
            return entry

    def list_blocklist(self) -> list[BlocklistResponse]:
        self.sync_if_stale()
        with self._lock:
            return list(self._blocklist.values())

    def list_audit_log(self) -> list[RuleAuditResponse]:
        if self._rule_repo is not None:
            return self._rule_repo.list_audit()
        with self._lock:
            return list(reversed(self._audit_log))

    def _record_audit(
        self,
        rule_id: str,
        actor: str,
        operation: str,
        before_state: dict[str, Any] | None,
        after_state: dict[str, Any] | None,
    ) -> None:
        entry = RuleAuditResponse(
            audit_id=str(uuid.uuid4()),
            rule_id=rule_id,
            actor=actor,
            operation=operation,
            before_state=before_state,
            after_state=after_state,
            timestamp=datetime.now(timezone.utc),
        )
        self._audit_log.append(entry)
        if self._rule_repo is not None:
            self._rule_repo.add_audit(entry)

    def evaluate(
        self,
        txn: TransactionRequest,
        amount_usd: float,
        velocity_count: int = 1,
        velocity_available: bool = True,
    ) -> RuleEvaluationResult:
        """Evaluate all enabled rules in priority order."""
        hour = int((txn.Time // 3600) % 24)
        rules = [r for r in self.list_rules() if r.enabled]

        triggered: list[TriggeredRuleDetail] = []
        total_risk = 0.0
        blocklist_hit = False
        override_decision: str | None = None
        override_rule_id: str | None = None

        with self._lock:
            blocklist_snapshot = dict(self._blocklist)

        for rule in rules:
            matched = False
            reason = ""

            if rule.condition_type == "BLOCKLIST_ENTITY":
                for etype in ("account_id", "device_id", "ip_address", "merchant_id"):
                    val = getattr(txn, etype)
                    if (etype, val) in blocklist_snapshot:
                        matched = True
                        blocklist_hit = True
                        reason = f"{etype}='{val}' is blocklisted"
                        break
            elif rule.condition_type == "AMOUNT_USD_GT":
                if amount_usd > rule.threshold:
                    matched = True
                    reason = f"Amount ${amount_usd:,.2f} USD > ${rule.threshold:,.2f}"
            elif rule.condition_type == "ODD_HOUR_AND_AMOUNT_GT":
                max_hour = int(rule.extra_param if rule.extra_param is not None else 4)
                if 0 <= hour <= max_hour and amount_usd > rule.threshold:
                    matched = True
                    reason = f"Odd hour ({hour}:00) and amount ${amount_usd:,.2f} USD > ${rule.threshold:,.2f}"
            elif rule.condition_type == "VELOCITY_COUNT_GT":
                if velocity_available and velocity_count > rule.threshold:
                    matched = True
                    reason = f"Velocity {velocity_count} txns > {int(rule.threshold)} in window"

            if not matched:
                continue

            total_risk = min(1.0, total_risk + rule.risk_weight)
            triggered.append(
                TriggeredRuleDetail(
                    rule_id=rule.rule_id,
                    name=rule.name,
                    action=rule.action,
                    risk_contribution=rule.risk_weight,
                    reason=reason,
                )
            )

            if rule.allow_override and override_decision is None:
                if rule.action == "FORCE_BLOCK":
                    override_decision = "BLOCK"
                    override_rule_id = rule.rule_id
                elif rule.action == "FORCE_REVIEW":
                    override_decision = "REVIEW"
                    override_rule_id = rule.rule_id
                elif rule.action == "FORCE_APPROVE" and not blocklist_hit:
                    # Security invariant: FORCE_APPROVE never bypasses a blocklist hit
                    override_decision = "APPROVE"
                    override_rule_id = rule.rule_id

        return RuleEvaluationResult(
            rule_score=round(total_risk, 6),
            triggered_rules=triggered,
            override_decision=override_decision,
            override_rule_id=override_rule_id,
        )
