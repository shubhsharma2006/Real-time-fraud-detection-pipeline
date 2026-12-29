"""Repository for PostgreSQL/SQLite entity-relationship graph edges and BFS traversal."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from fraudshield.models.graph import EntityEdgeRecord
from fraudshield.schemas.graph import EntityType, FraudRingSummary, GraphEdge, GraphNode

PLACEHOLDER_ENTITIES = {
    "acct_anonymous",
    "dev_unknown",
    "merch_unknown",
    "0.0.0.0",
    "",
}


def _node_key(entity_type: str, entity_id: str) -> str:
    return f"{entity_type}:{entity_id}"


class GraphRepository:
    """Stores directed entity edges and performs bounded bidirectional BFS traversals."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def upsert_transaction_edges(
        self,
        *,
        account_id: str,
        device_id: str,
        ip_address: str,
        merchant_id: str,
        payment_method: str,
        is_fraud: bool,
        ts: datetime | None = None,
    ) -> None:
        """Atomically record or update all entity edges emitted by a scored transaction."""
        if account_id in PLACEHOLDER_ENTITIES:
            return
        now = ts or datetime.now(timezone.utc)
        candidates = [
            ("account", account_id, "device", device_id, "USES_DEVICE"),
            ("account", account_id, "ip", ip_address, "FROM_IP"),
            ("account", account_id, "merchant", merchant_id, "AT_MERCHANT"),
            ("account", account_id, "payment_method", payment_method, "WITH_METHOD"),
        ]
        valid = [c for c in candidates if c[3] not in PLACEHOLDER_ENTITIES]
        if not valid:
            return

        with self._session_factory() as session:
            for src_t, src_i, dst_t, dst_i, rel in valid:
                existing = session.scalar(
                    select(EntityEdgeRecord).where(
                        and_(
                            EntityEdgeRecord.src_type == src_t,
                            EntityEdgeRecord.src_id == src_i,
                            EntityEdgeRecord.dst_type == dst_t,
                            EntityEdgeRecord.dst_id == dst_i,
                            EntityEdgeRecord.relation_type == rel,
                        )
                    )
                )
                if existing is None:
                    session.add(
                        EntityEdgeRecord(
                            src_type=src_t,
                            src_id=src_i,
                            dst_type=dst_t,
                            dst_id=dst_i,
                            relation_type=rel,
                            tx_count=1,
                            fraud_count=1 if is_fraud else 0,
                            first_seen_at=now,
                            last_seen_at=now,
                        )
                    )
                else:
                    existing.tx_count += 1
                    if is_fraud:
                        existing.fraud_count += 1
                    existing.last_seen_at = now
            session.commit()

    def get_neighborhood(
        self,
        entity_type: EntityType,
        entity_id: str,
        *,
        max_depth: int = 2,
        max_nodes: int = 100,
        skip_hubs: set[str] | None = None,
    ) -> tuple[list[GraphNode], list[GraphEdge]]:
        """Bounded bidirectional BFS returning nodes and edges up to `max_depth` hops."""
        ignored = skip_hubs or set()
        root_key = _node_key(entity_type, entity_id)
        visited: dict[str, GraphNode] = {
            root_key: GraphNode(
                id=root_key,
                entity_type=entity_type,
                entity_id=entity_id,
                hop=0,
            )
        }
        seen_edges: dict[tuple[str, str, str], GraphEdge] = {}
        queue: deque[tuple[str, str, int]] = deque([(entity_type, entity_id, 0)])

        with self._session_factory() as session:
            while queue and len(visited) < max_nodes:
                cur_type, cur_id, depth = queue.popleft()
                if depth >= max_depth:
                    continue
                if depth > 0 and cur_id in ignored:
                    continue

                rows = session.scalars(
                    select(EntityEdgeRecord).where(
                        or_(
                            and_(
                                EntityEdgeRecord.src_type == cur_type,
                                EntityEdgeRecord.src_id == cur_id,
                            ),
                            and_(
                                EntityEdgeRecord.dst_type == cur_type,
                                EntityEdgeRecord.dst_id == cur_id,
                            ),
                        )
                    )
                ).all()

                for row in rows:
                    src_k = _node_key(row.src_type, row.src_id)
                    dst_k = _node_key(row.dst_type, row.dst_id)

                    # Skip expanding trusted shared hubs past hop 0 to prevent supernode blowup
                    other_type, other_id, other_k = (
                        (row.dst_type, row.dst_id, dst_k)
                        if src_k == _node_key(cur_type, cur_id)
                        else (row.src_type, row.src_id, src_k)
                    )
                    if other_id in ignored and other_k != root_key:
                        continue

                    edge_sig = (src_k, dst_k, row.relation_type)
                    if edge_sig not in seen_edges:
                        seen_edges[edge_sig] = GraphEdge(
                            src=src_k,
                            dst=dst_k,
                            relation_type=row.relation_type,
                            tx_count=row.tx_count,
                            fraud_count=row.fraud_count,
                            last_seen_at=row.last_seen_at,
                        )
                        visited[_node_key(cur_type, cur_id)].tx_count += row.tx_count
                        visited[_node_key(cur_type, cur_id)].fraud_count += row.fraud_count

                    if other_k not in visited and len(visited) < max_nodes:
                        visited[other_k] = GraphNode(
                            id=other_k,
                            entity_type=other_type,  # type: ignore[arg-type]
                            entity_id=other_id,
                            tx_count=row.tx_count,
                            fraud_count=row.fraud_count,
                            hop=depth + 1,
                        )
                        queue.append((other_type, other_id, depth + 1))

        return list(visited.values()), list(seen_edges.values())

    def list_suspicious_rings(
        self,
        limit: int = 20,
        skip_hubs: set[str] | None = None,
    ) -> list[FraudRingSummary]:
        """Identify hub devices/IPs shared by >= 2 distinct accounts, ranked by fraud risk."""
        ignored = skip_hubs or set()
        with self._session_factory() as session:
            rows = session.scalars(
                select(EntityEdgeRecord).where(
                    EntityEdgeRecord.dst_type.in_(["device", "ip"])
                )
            ).all()

        hubs: dict[tuple[str, str], dict[str, object]] = {}
        for row in rows:
            if row.dst_id in ignored or row.dst_id in PLACEHOLDER_ENTITIES:
                continue
            key = (row.dst_type, row.dst_id)
            bucket = hubs.setdefault(
                key,
                {
                    "accounts": set(),
                    "tx_count": 0,
                    "fraud_count": 0,
                    "last_seen_at": row.last_seen_at,
                },
            )
            accts = bucket["accounts"]
            assert isinstance(accts, set)
            accts.add(row.src_id)
            bucket["tx_count"] = int(bucket["tx_count"]) + row.tx_count  # type: ignore[arg-type]
            bucket["fraud_count"] = int(bucket["fraud_count"]) + row.fraud_count  # type: ignore[arg-type]
            if row.last_seen_at > bucket["last_seen_at"]:  # type: ignore[operator]
                bucket["last_seen_at"] = row.last_seen_at

        summaries: list[FraudRingSummary] = []
        for (hub_type, hub_id), bucket in hubs.items():
            accts = sorted(bucket["accounts"])  # type: ignore[arg-type]
            acct_count = len(accts)
            fraud_count = int(bucket["fraud_count"])  # type: ignore[arg-type]
            tx_count = int(bucket["tx_count"])  # type: ignore[arg-type]
            if acct_count < 2 and fraud_count == 0:
                continue
            risk = min(
                1.0,
                0.20 * min(acct_count - 1, 3)
                + (0.45 if fraud_count > 0 and acct_count >= 2 else 0.25 if fraud_count > 0 else 0.0),
            )
            summaries.append(
                FraudRingSummary(
                    hub_type=hub_type,  # type: ignore[arg-type]
                    hub_id=hub_id,
                    account_count=acct_count,
                    tx_count=tx_count,
                    fraud_count=fraud_count,
                    risk_score=round(risk, 4),
                    sample_accounts=accts[:6],
                    last_seen_at=bucket["last_seen_at"],  # type: ignore[arg-type]
                )
            )

        summaries.sort(key=lambda r: (r.risk_score, r.fraud_count, r.account_count), reverse=True)
        return summaries[:limit]
