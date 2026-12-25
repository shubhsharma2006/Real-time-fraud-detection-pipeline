"""Add alerts, event_outbox, and alert_config tables for Component 2.

Revision ID: 0004_alerts_and_outbox
Revises: 0003_system_state_and_users
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0004_alerts_and_outbox"
down_revision = "0003_system_state_and_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("alerts"):
        op.create_table(
            "alerts",
            sa.Column("alert_id", sa.String(length=64), primary_key=True),
            sa.Column("event_id", sa.String(length=64), nullable=False),
            sa.Column("transaction_id", sa.String(length=64), nullable=False),
            sa.Column("alert_type", sa.String(length=64), nullable=False),
            sa.Column("account_id", sa.String(length=128), nullable=False),
            sa.Column("device_id", sa.String(length=128), nullable=False),
            sa.Column("ip_address", sa.String(length=64), nullable=False),
            sa.Column("severity", sa.String(length=16), nullable=False),
            sa.Column("risk_score", sa.Float(), nullable=False),
            sa.Column("decision", sa.String(length=16), nullable=False),
            sa.Column("reason", sa.String(length=512), nullable=False),
            sa.Column("metadata_json", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("acknowledged_by", sa.String(length=128), nullable=True),
            sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("resolved_by", sa.String(length=128), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("transaction_id", "alert_type", name="uq_alerts_txn_type"),
        )
        op.create_index("ix_alerts_event_id", "alerts", ["event_id"])
        op.create_index("ix_alerts_transaction_id", "alerts", ["transaction_id"])
        op.create_index("ix_alerts_alert_type", "alerts", ["alert_type"])
        op.create_index("ix_alerts_account_id", "alerts", ["account_id"])
        op.create_index("ix_alerts_severity", "alerts", ["severity"])
        op.create_index("ix_alerts_status", "alerts", ["status"])
        op.create_index("ix_alerts_created_at", "alerts", ["created_at"])
        op.create_index("ix_alerts_status_severity_ts", "alerts", ["status", "severity", "created_at"])

    if not inspector.has_table("event_outbox"):
        op.create_table(
            "event_outbox",
            sa.Column("seq_id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("event_id", sa.String(length=64), nullable=False, unique=True),
            sa.Column("event_type", sa.String(length=64), nullable=False),
            sa.Column("payload_json", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=16), nullable=False),
            sa.Column("attempt_count", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_event_outbox_event_id", "event_outbox", ["event_id"])
        op.create_index("ix_event_outbox_event_type", "event_outbox", ["event_type"])
        op.create_index("ix_event_outbox_status", "event_outbox", ["status"])
        op.create_index("ix_event_outbox_created_at", "event_outbox", ["created_at"])

    if not inspector.has_table("alert_config"):
        op.create_table(
            "alert_config",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("medium_risk_threshold", sa.Float(), nullable=False),
            sa.Column("high_risk_threshold", sa.Float(), nullable=False),
            sa.Column("critical_risk_threshold", sa.Float(), nullable=False),
            sa.Column("velocity_alert_count", sa.Integer(), nullable=False),
            sa.Column("shared_device_ip_threshold", sa.Integer(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("alert_config")
    op.drop_table("event_outbox")
    op.drop_table("alerts")
