"""Add occurrence_count, first_seen_at, and last_seen_at to alerts for burst grouping.

Revision ID: 0005_alert_grouping
Revises: 0004_alerts_and_outbox
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_alert_grouping"
down_revision = "0004_alerts_and_outbox"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("alerts"):
        cols = {c["name"] for c in inspector.get_columns("alerts")}
        if "occurrence_count" not in cols:
            op.add_column(
                "alerts",
                sa.Column("occurrence_count", sa.Integer(), nullable=False, server_default="1"),
            )
        if "first_seen_at" not in cols:
            op.add_column(
                "alerts",
                sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=True),
            )
        if "last_seen_at" not in cols:
            op.add_column(
                "alerts",
                sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            )


def downgrade() -> None:
    op.drop_column("alerts", "last_seen_at")
    op.drop_column("alerts", "first_seen_at")
    op.drop_column("alerts", "occurrence_count")
