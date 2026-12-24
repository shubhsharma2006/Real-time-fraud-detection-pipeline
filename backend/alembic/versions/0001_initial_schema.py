"""Initial FraudShield Component 1 schema.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("transactions"):
        op.create_table(
            "transactions",
            sa.Column("transaction_id", sa.String(length=64), primary_key=True),
            sa.Column("idempotency_key", sa.String(length=128), nullable=True, unique=True),
            sa.Column("account_id", sa.String(length=128), nullable=False),
            sa.Column("device_id", sa.String(length=128), nullable=False),
            sa.Column("amount_usd", sa.Float(), nullable=False),
            sa.Column("currency", sa.String(length=8), nullable=False),
            sa.Column("decision", sa.String(length=16), nullable=False),
            sa.Column("final_risk_score", sa.Float(), nullable=False),
            sa.Column("supervised_score", sa.Float(), nullable=False),
            sa.Column("anomaly_score", sa.Float(), nullable=False),
            sa.Column("rule_score", sa.Float(), nullable=False),
            sa.Column("triggered_rules_json", sa.Text(), nullable=False),
            sa.Column("override_applied", sa.String(length=128), nullable=True),
            sa.Column("model_version", sa.String(length=32), nullable=False),
            sa.Column("latency_ms", sa.Float(), nullable=False),
            sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_transactions_account_id", "transactions", ["account_id"])
        op.create_index("ix_transactions_device_id", "transactions", ["device_id"])
        op.create_index("ix_transactions_decision", "transactions", ["decision"])
        op.create_index("ix_transactions_timestamp", "transactions", ["timestamp"])
        op.create_index("ix_transactions_decision_ts", "transactions", ["decision", "timestamp"])

    if not inspector.has_table("fraud_rules"):
        op.create_table(
            "fraud_rules",
            sa.Column("rule_id", sa.String(length=64), primary_key=True),
            sa.Column("name", sa.String(length=128), nullable=False),
            sa.Column("description", sa.String(length=512), nullable=False),
            sa.Column("condition_type", sa.String(length=64), nullable=False),
            sa.Column("threshold", sa.Float(), nullable=False),
            sa.Column("extra_param", sa.Float(), nullable=True),
            sa.Column("risk_weight", sa.Float(), nullable=False),
            sa.Column("action", sa.String(length=32), nullable=False),
            sa.Column("allow_override", sa.Boolean(), nullable=False),
            sa.Column("priority", sa.Integer(), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )

    if not inspector.has_table("rule_audit_log"):
        op.create_table(
            "rule_audit_log",
            sa.Column("audit_id", sa.String(length=64), primary_key=True),
            sa.Column("rule_id", sa.String(length=64), nullable=False),
            sa.Column("actor", sa.String(length=128), nullable=False),
            sa.Column("operation", sa.String(length=32), nullable=False),
            sa.Column("before_json", sa.Text(), nullable=True),
            sa.Column("after_json", sa.Text(), nullable=True),
            sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_rule_audit_log_rule_id", "rule_audit_log", ["rule_id"])
        op.create_index("ix_rule_audit_log_timestamp", "rule_audit_log", ["timestamp"])

    if not inspector.has_table("entity_blocklist"):
        op.create_table(
            "entity_blocklist",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("entity_type", sa.String(length=32), nullable=False),
            sa.Column("entity_value", sa.String(length=128), nullable=False),
            sa.Column("reason", sa.String(length=256), nullable=False),
            sa.Column("created_by", sa.String(length=128), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("entity_type", "entity_value", name="uq_blocklist_entity"),
        )

    if not inspector.has_table("model_registry"):
        op.create_table(
            "model_registry",
            sa.Column("version", sa.String(length=32), primary_key=True),
            sa.Column("trained_on", sa.String(length=32), nullable=False),
            sa.Column("schema_hash", sa.String(length=64), nullable=False),
            sa.Column("metrics_json", sa.Text(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("model_registry")
    op.drop_table("entity_blocklist")
    op.drop_index("ix_rule_audit_log_timestamp", table_name="rule_audit_log")
    op.drop_index("ix_rule_audit_log_rule_id", table_name="rule_audit_log")
    op.drop_table("rule_audit_log")
    op.drop_table("fraud_rules")
    op.drop_index("ix_transactions_decision_ts", table_name="transactions")
    op.drop_index("ix_transactions_timestamp", table_name="transactions")
    op.drop_index("ix_transactions_decision", table_name="transactions")
    op.drop_index("ix_transactions_device_id", table_name="transactions")
    op.drop_index("ix_transactions_account_id", table_name="transactions")
    op.drop_table("transactions")
