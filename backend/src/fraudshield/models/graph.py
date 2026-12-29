"""ORM model for Component 4 entity-relationship graph edges."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from fraudshield.models.base import Base


class EntityEdgeRecord(Base):
    """Directed edge linking account <-> device / IP / merchant / payment_method."""

    __tablename__ = "entity_edges"
    __table_args__ = (
        UniqueConstraint(
            "src_type",
            "src_id",
            "dst_type",
            "dst_id",
            "relation_type",
            name="uq_entity_edge",
        ),
        Index("ix_entity_edges_src", "src_type", "src_id"),
        Index("ix_entity_edges_dst", "dst_type", "dst_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    src_type: Mapped[str] = mapped_column(String(32), nullable=False)
    src_id: Mapped[str] = mapped_column(String(128), nullable=False)
    dst_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dst_id: Mapped[str] = mapped_column(String(128), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    tx_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    fraud_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
