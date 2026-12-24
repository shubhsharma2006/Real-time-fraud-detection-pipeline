"""Add users and system_state tables for JWT RBAC and multi-replica sync.

Revision ID: 0003_system_state_and_users
Revises: 0002_dlq_replay_audit
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_system_state_and_users"
down_revision = "0002_dlq_replay_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table("users"):
        op.create_table(
            "users",
            sa.Column("user_id", sa.String(length=64), primary_key=True),
            sa.Column("username", sa.String(length=64), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(length=256), nullable=False),
            sa.Column("role", sa.String(length=16), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_users_username", "users", ["username"])

    if not inspector.has_table("system_state"):
        op.create_table(
            "system_state",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("rules_version", sa.Integer(), nullable=False),
            sa.Column("active_model_version", sa.String(length=32), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )


def downgrade() -> None:
    op.drop_table("system_state")
    op.drop_index("ix_users_username", table_name="users")
    op.drop_table("users")
