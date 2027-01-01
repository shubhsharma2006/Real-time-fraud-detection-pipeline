"""Create shadow_predictions, challenge_verifications, and chargeback_events tables (Enterprise v2).

Revision ID: 0009_enterprise_v2_signals
Revises: 0008_investigation_cases
Create Date: 2027-01-02
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0009_enterprise_v2_signals"
down_revision = "0008_investigation_cases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shadow_predictions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("transaction_id", sa.String(length=64), nullable=False),
        sa.Column("champion_version", sa.String(length=64), nullable=False),
        sa.Column("shadow_version", sa.String(length=64), nullable=False),
        sa.Column("champion_score", sa.Float(), nullable=False),
        sa.Column("champion_decision", sa.String(length=16), nullable=False),
        sa.Column("shadow_score", sa.Float(), nullable=False),
        sa.Column("shadow_decision", sa.String(length=16), nullable=False),
        sa.Column("latency_ms", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shadow_txn_id", "shadow_predictions", ["transaction_id"])

    op.create_table(
        "challenge_verifications",
        sa.Column("challenge_id", sa.String(length=64), primary_key=True),
        sa.Column("transaction_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("account_id", sa.String(length=128), nullable=False),
        sa.Column("method", sa.String(length=24), nullable=False, server_default="3DS2"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="PENDING"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "chargeback_events",
        sa.Column("chargeback_id", sa.String(length=64), primary_key=True),
        sa.Column("transaction_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("amount_usd", sa.Float(), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("case_id", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("chargeback_events")
    op.drop_table("challenge_verifications")
    op.drop_index("ix_shadow_txn_id", table_name="shadow_predictions")
    op.drop_table("shadow_predictions")
