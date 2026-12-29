"""Create entity_edges table for Component 4 Graph-Based Fraud Detection.

Revision ID: 0007_entity_graph
Revises: 0006_transaction_explanations
Create Date: 2026-12-27
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0007_entity_graph"
down_revision = "0006_transaction_explanations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "entity_edges",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("src_type", sa.String(length=32), nullable=False),
        sa.Column("src_id", sa.String(length=128), nullable=False),
        sa.Column("dst_type", sa.String(length=32), nullable=False),
        sa.Column("dst_id", sa.String(length=128), nullable=False),
        sa.Column("relation_type", sa.String(length=32), nullable=False),
        sa.Column("tx_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("fraud_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "src_type",
            "src_id",
            "dst_type",
            "dst_id",
            "relation_type",
            name="uq_entity_edge",
        ),
    )
    op.create_index("ix_entity_edges_src", "entity_edges", ["src_type", "src_id"])
    op.create_index("ix_entity_edges_dst", "entity_edges", ["dst_type", "dst_id"])


def downgrade() -> None:
    op.drop_index("ix_entity_edges_dst", table_name="entity_edges")
    op.drop_index("ix_entity_edges_src", table_name="entity_edges")
    op.drop_table("entity_edges")
