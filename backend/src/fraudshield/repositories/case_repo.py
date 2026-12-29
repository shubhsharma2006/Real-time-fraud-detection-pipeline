"""Repository for Component 5 investigation cases, links, notes, and immutable audit trail."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.case import (
    CaseAlertLinkRecord,
    CaseAuditRecord,
    CaseNoteRecord,
    InvestigationCaseRecord,
)
from fraudshield.schemas.case import (
    CaseAuditResponse,
    CaseCreate,
    CaseDetailResponse,
    CaseDisposition,
    CaseLinkResponse,
    CaseMetricsResponse,
    CaseNoteResponse,
    CaseSummary,
)


class CaseNotFoundError(Exception):
    pass


class CaseClosedError(Exception):
    pass


def _to_summary(rec: InvestigationCaseRecord) -> CaseSummary:
    return CaseSummary(
        case_id=rec.case_id,
        title=rec.title,
        account_id=rec.account_id,
        priority=rec.priority,  # type: ignore[arg-type]
        status=rec.status,  # type: ignore[arg-type]
        assigned_to=rec.assigned_to,
        disposition=rec.disposition,  # type: ignore[arg-type]
        summary=rec.summary,
        created_by=rec.created_by,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        closed_by=rec.closed_by,
        closed_at=rec.closed_at,
    )


def _add_audit(session: Session, case_id: str, actor: str, action: str, details: dict[str, Any] | None = None) -> None:
    session.add(
        CaseAuditRecord(
            audit_id=f"ca_{uuid.uuid4().hex[:16]}",
            case_id=case_id,
            actor=actor,
            action=action,
            details_json=json.dumps(details or {}),
            created_at=datetime.now(timezone.utc),
        )
    )


class CaseRepository:
    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def create_case(self, payload: CaseCreate, actor: str) -> CaseDetailResponse:
        now = datetime.now(timezone.utc)
        case_id = f"case_{uuid.uuid4().hex[:12]}"
        with self._session_factory() as session:
            rec = InvestigationCaseRecord(
                case_id=case_id,
                title=payload.title,
                account_id=payload.account_id,
                priority=payload.priority,
                status="OPEN",
                summary=payload.summary,
                created_by=actor,
                created_at=now,
                updated_at=now,
            )
            session.add(rec)
            session.flush()
            for aid in dict.fromkeys(payload.alert_ids):
                session.add(
                    CaseAlertLinkRecord(case_id=case_id, alert_id=aid, added_by=actor, added_at=now)
                )
            for tid in dict.fromkeys(payload.transaction_ids):
                session.add(
                    CaseAlertLinkRecord(case_id=case_id, transaction_id=tid, added_by=actor, added_at=now)
                )
            _add_audit(
                session,
                case_id,
                actor,
                "CREATED",
                {"priority": payload.priority, "alerts": len(payload.alert_ids), "txns": len(payload.transaction_ids)},
            )
            session.commit()
        return self.get_case_detail(case_id)

    def list_cases(
        self,
        *,
        status_filter: str | None = None,
        priority: str | None = None,
        assigned_to: str | None = None,
        disposition: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[CaseSummary], int]:
        stmt = select(InvestigationCaseRecord)
        count_stmt = select(func.count()).select_from(InvestigationCaseRecord)
        if status_filter:
            stmt = stmt.where(InvestigationCaseRecord.status == status_filter)
            count_stmt = count_stmt.where(InvestigationCaseRecord.status == status_filter)
        if priority:
            stmt = stmt.where(InvestigationCaseRecord.priority == priority)
            count_stmt = count_stmt.where(InvestigationCaseRecord.priority == priority)
        if assigned_to:
            stmt = stmt.where(InvestigationCaseRecord.assigned_to == assigned_to)
            count_stmt = count_stmt.where(InvestigationCaseRecord.assigned_to == assigned_to)
        if disposition:
            stmt = stmt.where(InvestigationCaseRecord.disposition == disposition)
            count_stmt = count_stmt.where(InvestigationCaseRecord.disposition == disposition)

        with self._session_factory() as session:
            total = int(session.scalar(count_stmt) or 0)
            rows = session.scalars(
                stmt.order_by(desc(InvestigationCaseRecord.updated_at)).limit(limit).offset(offset)
            ).all()
            return [_to_summary(r) for r in rows], total

    def get_case_detail(self, case_id: str) -> CaseDetailResponse:
        with self._session_factory() as session:
            rec = session.get(InvestigationCaseRecord, case_id)
            if rec is None:
                raise CaseNotFoundError(f"Case '{case_id}' not found.")
            links = session.scalars(
                select(CaseAlertLinkRecord).where(CaseAlertLinkRecord.case_id == case_id)
            ).all()
            notes = session.scalars(
                select(CaseNoteRecord)
                .where(CaseNoteRecord.case_id == case_id)
                .order_by(CaseNoteRecord.created_at)
            ).all()
            audits = session.scalars(
                select(CaseAuditRecord)
                .where(CaseAuditRecord.case_id == case_id)
                .order_by(CaseAuditRecord.created_at)
            ).all()
            base = _to_summary(rec)
            return CaseDetailResponse(
                **base.model_dump(),
                links=[
                    CaseLinkResponse(
                        id=l.id, alert_id=l.alert_id, transaction_id=l.transaction_id, added_by=l.added_by, added_at=l.added_at
                    )
                    for l in links
                ],
                notes=[
                    CaseNoteResponse(note_id=n.note_id, author=n.author, body=n.body, created_at=n.created_at)
                    for n in notes
                ],
                audit_log=[
                    CaseAuditResponse(
                        audit_id=a.audit_id,
                        actor=a.actor,
                        action=a.action,
                        details=json.loads(a.details_json or "{}"),
                        created_at=a.created_at,
                    )
                    for a in audits
                ],
            )

    def link_entity(
        self, case_id: str, *, alert_id: str | None, transaction_id: str | None, actor: str
    ) -> CaseDetailResponse:
        with self._session_factory() as session:
            rec = session.get(InvestigationCaseRecord, case_id)
            if rec is None:
                raise CaseNotFoundError(f"Case '{case_id}' not found.")
            if rec.status == "CLOSED":
                raise CaseClosedError(f"Case '{case_id}' is already CLOSED.")
            now = datetime.now(timezone.utc)
            if alert_id:
                exists = session.scalar(
                    select(CaseAlertLinkRecord).where(
                        CaseAlertLinkRecord.case_id == case_id,
                        CaseAlertLinkRecord.alert_id == alert_id,
                    )
                )
                if exists is None:
                    session.add(
                        CaseAlertLinkRecord(case_id=case_id, alert_id=alert_id, added_by=actor, added_at=now)
                    )
            if transaction_id:
                exists = session.scalar(
                    select(CaseAlertLinkRecord).where(
                        CaseAlertLinkRecord.case_id == case_id,
                        CaseAlertLinkRecord.transaction_id == transaction_id,
                    )
                )
                if exists is None:
                    session.add(
                        CaseAlertLinkRecord(
                            case_id=case_id, transaction_id=transaction_id, added_by=actor, added_at=now
                        )
                    )
            rec.updated_at = now
            _add_audit(session, case_id, actor, "ALERT_LINKED", {"alert_id": alert_id, "transaction_id": transaction_id})
            session.commit()
        return self.get_case_detail(case_id)

    def assign_case(self, case_id: str, assigned_to: str, actor: str) -> CaseDetailResponse:
        with self._session_factory() as session:
            rec = session.get(InvestigationCaseRecord, case_id)
            if rec is None:
                raise CaseNotFoundError(f"Case '{case_id}' not found.")
            if rec.status == "CLOSED":
                raise CaseClosedError(f"Case '{case_id}' is already CLOSED.")
            rec.assigned_to = assigned_to
            if rec.status == "OPEN":
                rec.status = "IN_REVIEW"
            rec.updated_at = datetime.now(timezone.utc)
            _add_audit(session, case_id, actor, "ASSIGNED", {"assigned_to": assigned_to, "status": rec.status})
            session.commit()
        return self.get_case_detail(case_id)

    def update_status(self, case_id: str, new_status: str, actor: str) -> CaseDetailResponse:
        with self._session_factory() as session:
            rec = session.get(InvestigationCaseRecord, case_id)
            if rec is None:
                raise CaseNotFoundError(f"Case '{case_id}' not found.")
            if rec.status == "CLOSED":
                raise CaseClosedError(f"Case '{case_id}' is already CLOSED.")
            prev = rec.status
            rec.status = new_status
            rec.updated_at = datetime.now(timezone.utc)
            _add_audit(session, case_id, actor, "STATUS_CHANGED", {"from": prev, "to": new_status})
            session.commit()
        return self.get_case_detail(case_id)

    def add_note(self, case_id: str, body: str, actor: str) -> CaseDetailResponse:
        with self._session_factory() as session:
            rec = session.get(InvestigationCaseRecord, case_id)
            if rec is None:
                raise CaseNotFoundError(f"Case '{case_id}' not found.")
            if rec.status == "CLOSED":
                raise CaseClosedError(f"Case '{case_id}' is already CLOSED.")
            now = datetime.now(timezone.utc)
            note_id = f"note_{uuid.uuid4().hex[:12]}"
            session.add(CaseNoteRecord(note_id=note_id, case_id=case_id, author=actor, body=body, created_at=now))
            rec.updated_at = now
            _add_audit(session, case_id, actor, "NOTE_ADDED", {"note_id": note_id})
            session.commit()
        return self.get_case_detail(case_id)

    def close_case(
        self, case_id: str, disposition: CaseDisposition, summary: str | None, actor: str
    ) -> CaseDetailResponse:
        with self._session_factory() as session:
            rec = session.get(InvestigationCaseRecord, case_id)
            if rec is None:
                raise CaseNotFoundError(f"Case '{case_id}' not found.")
            if rec.status == "CLOSED":
                raise CaseClosedError(f"Case '{case_id}' is already CLOSED.")
            now = datetime.now(timezone.utc)
            rec.status = "CLOSED"
            rec.disposition = disposition
            if summary is not None:
                rec.summary = summary
            rec.closed_by = actor
            rec.closed_at = now
            rec.updated_at = now
            _add_audit(session, case_id, actor, "CLOSED", {"disposition": disposition})
            session.commit()
        return self.get_case_detail(case_id)

    def get_metrics(self) -> CaseMetricsResponse:
        with self._session_factory() as session:
            rows = session.scalars(select(InvestigationCaseRecord)).all()
        by_status: dict[str, int] = {"OPEN": 0, "IN_REVIEW": 0, "ESCALATED": 0, "CLOSED": 0}
        by_disp: dict[str, int] = {"CONFIRMED_FRAUD": 0, "FALSE_POSITIVE": 0, "INCONCLUSIVE": 0}
        for r in rows:
            by_status[r.status] = by_status.get(r.status, 0) + 1
            if r.disposition:
                by_disp[r.disposition] = by_disp.get(r.disposition, 0) + 1
        return CaseMetricsResponse(total=len(rows), by_status=by_status, by_disposition=by_disp)
