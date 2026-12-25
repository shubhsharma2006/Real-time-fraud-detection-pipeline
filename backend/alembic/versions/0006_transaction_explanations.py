"""Add features_json to transactions and create transaction_explanations table.

Revision ID: 0006_transaction_explanations
Revises: 0005_alert_grouping
Create Date: 2026-12-25
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006_transaction_explanations"
down_revision = "0005_alert_grouping"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table("transactions"):
        cols = {c["name"] for c in inspector.get_columns("transactions")}
        if "features_json" not in cols:
            op.add_column("transactions", sa.Column("features_json", sa.Text(), nullable=True))

    if not inspector.has_table("transaction_explanations"):
        op.create_table(
            "transaction_explanations",
            sa.Column("transaction_id", sa.String(length=64), primary_key=True),
            sa.Column("base_value", sa.Float(), nullable=False),
            sa.Column("explainer_type", sa.String(length=32), nullable=False),
            sa.Column("top_features_json", sa.Text(), nullable=False),
            sa.Column("anomaly_drivers_json", sa.Text(), nullable=False),
            sa.Column("reason_codes_json", sa.Text(), nullable=False),
            sa.Column("model_version", sa.String(length=32), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("transaction_explanations")
    op.drop_column("transactions", "features_json")
