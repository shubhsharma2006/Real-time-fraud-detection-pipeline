"""Create investigation_cases, case_alerts, case_notes, and case_audit_log tables (Component 5).

Revision ID: 0008_investigation_cases
Revises: 0007_entity_graph
Create Date: 2026-12-30
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0008_investigation_cases"
down_revision = "0007_entity_graph"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "investigation_cases",
        sa.Column("case_id", sa.String(length=64), primary_key=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("account_id", sa.String(length=128), nullable=False),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="MEDIUM"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="OPEN"),
        sa.Column("assigned_to", sa.String(length=128), nullable=True),
        sa.Column("disposition", sa.String(length=32), nullable=True),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_by", sa.String(length=128), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_cases_status_priority", "investigation_cases", ["status", "priority"])
    op.create_index("ix_cases_account_id", "investigation_cases", ["account_id"])

    op.create_table(
        "case_alerts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("case_id", sa.String(length=64), sa.ForeignKey("investigation_cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("alert_id", sa.String(length=64), nullable=True),
        sa.Column("transaction_id", sa.String(length=64), nullable=True),
        sa.Column("added_by", sa.String(length=128), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "alert_id", name="uq_case_alert"),
        sa.UniqueConstraint("case_id", "transaction_id", name="uq_case_txn"),
    )
    op.create_index("ix_case_alerts_case_id", "case_alerts", ["case_id"])

    op.create_table(
        "case_notes",
        sa.Column("note_id", sa.String(length=64), primary_key=True),
        sa.Column("case_id", sa.String(length=64), sa.ForeignKey("investigation_cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("author", sa.String(length=128), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_case_notes_case_id", "case_notes", ["case_id"])

    op.create_table(
        "case_audit_log",
        sa.Column("audit_id", sa.String(length=64), primary_key=True),
        sa.Column("case_id", sa.String(length=64), sa.ForeignKey("investigation_cases.case_id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_case_audit_case_id", "case_audit_log", ["case_id"])


def downgrade() -> None:
    op.drop_table("case_audit_log")
    op.drop_table("case_notes")
    op.drop_table("case_alerts")
    op.drop_table("investigation_cases")
