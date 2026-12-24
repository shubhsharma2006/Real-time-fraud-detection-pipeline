"""Add dlq_replay_audit table.

Revision ID: 0002_dlq_replay_audit
Revises: 0001_initial_schema
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0002_dlq_replay_audit"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("dlq_replay_audit"):
        op.create_table(
            "dlq_replay_audit",
            sa.Column("replay_id", sa.String(length=64), primary_key=True),
            sa.Column("actor", sa.String(length=128), nullable=False),
            sa.Column("attempted", sa.Integer(), nullable=False),
            sa.Column("replayed", sa.Integer(), nullable=False),
            sa.Column("skipped_invalid", sa.Integer(), nullable=False),
            sa.Column("failed", sa.Integer(), nullable=False),
            sa.Column("details_json", sa.Text(), nullable=False),
            sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_dlq_replay_audit_timestamp", "dlq_replay_audit", ["timestamp"])


def downgrade() -> None:
    op.drop_index("ix_dlq_replay_audit_timestamp", table_name="dlq_replay_audit")
    op.drop_table("dlq_replay_audit")
