"""Component 4 Graph Intelligence Service: multi-hop ring detection & risk scoring."""

from __future__ import annotations

from fraudshield.repositories.graph_repo import GraphRepository
from fraudshield.schemas.graph import EntityGraphResponse, EntityType, FraudRingSummary, GraphRiskResult
from fraudshield.schemas.transaction import TransactionRequest


class GraphService:
    """Scores transactions using 2-hop entity neighborhoods and fraud-ring signals."""

    def __init__(
        self,
        graph_repo: GraphRepository,
        trusted_shared_ips: list[str] | None = None,
        trusted_shared_devices: list[str] | None = None,
    ) -> None:
        self.graph_repo = graph_repo
        self.skip_hubs: set[str] = set(trusted_shared_ips or []) | set(trusted_shared_devices or [])

    def evaluate_entity_graph(self, txn: TransactionRequest) -> GraphRiskResult:
        """Compute bounded 2-hop graph risk for the incoming transaction's account."""
        nodes, edges = self.graph_repo.get_neighborhood(
            "account",
            txn.account_id,
            max_depth=2,
            max_nodes=80,
            skip_hubs=self.skip_hubs,
        )
        # Also include direct neighborhood of the transaction's device/IP if not yet linked to account
        extra_accounts: set[str] = {n.entity_id for n in nodes if n.entity_type == "account" and n.entity_id != txn.account_id}
        fraud_count = sum(e.fraud_count for e in edges)

        for e_type, e_id in (("device", txn.device_id), ("ip", txn.ip_address)):
            if not e_id or e_id in self.skip_hubs:
                continue
            h_nodes, h_edges = self.graph_repo.get_neighborhood(
                e_type,  # type: ignore[arg-type]
                e_id,
                max_depth=1,
                max_nodes=40,
                skip_hubs=self.skip_hubs,
            )
            for n in h_nodes:
                if n.entity_type == "account" and n.entity_id != txn.account_id:
                    extra_accounts.add(n.entity_id)
            fraud_count = max(fraud_count, sum(e.fraud_count for e in h_edges))

        connected_accts = len(extra_accounts)
        ring_detected = connected_accts >= 1 and fraud_count > 0

        score = 0.0
        reason: str | None = None
        if ring_detected:
            score = min(1.0, 0.55 + 0.15 * min(connected_accts, 2) + 0.10 * min(fraud_count, 2))
            reason = f"Linked via shared device/IP to {connected_accts} other account(s) with {fraud_count} prior BLOCK event(s)"
        elif connected_accts >= 3:
            score = min(0.60, 0.18 * min(connected_accts - 1, 3))
            reason = f"Shared device/IP connected to {connected_accts + 1} accounts"
        elif fraud_count > 0:
            score = min(0.50, 0.25 + 0.10 * min(fraud_count, 2))
            reason = f"Entity neighborhood contains {fraud_count} prior BLOCK event(s)"

        return GraphRiskResult(
            graph_risk_score=round(score, 6),
            ring_detected=ring_detected,
            connected_accounts=connected_accts,
            connected_fraud_count=fraud_count,
            reason=reason,
        )

    def record_transaction(self, txn: TransactionRequest, *, is_fraud: bool) -> None:
        self.graph_repo.upsert_transaction_edges(
            account_id=txn.account_id,
            device_id=txn.device_id,
            ip_address=txn.ip_address,
            merchant_id=txn.merchant_id,
            payment_method=txn.payment_method,
            is_fraud=is_fraud,
        )

    def get_entity_graph(self, entity_type: EntityType, entity_id: str) -> EntityGraphResponse:
        nodes, edges = self.graph_repo.get_neighborhood(
            entity_type,
            entity_id,
            max_depth=2,
            max_nodes=100,
            skip_hubs=self.skip_hubs,
        )
        fraud_count = sum(e.fraud_count for e in edges)
        acct_count = len({n.entity_id for n in nodes if n.entity_type == "account"})
        ring_detected = acct_count >= 2 and fraud_count > 0
        risk = (
            min(1.0, 0.55 + 0.15 * min(acct_count - 1, 2) + 0.10 * min(fraud_count, 2))
            if ring_detected
            else min(0.60, 0.18 * max(0, acct_count - 1) + (0.25 if fraud_count > 0 else 0.0))
        )
        return EntityGraphResponse(
            root_type=entity_type,
            root_id=entity_id,
            risk_score=round(risk, 4),
            ring_detected=ring_detected,
            connected_fraud_count=fraud_count,
            nodes=nodes,
            edges=edges,
        )

    def list_suspicious_rings(self, limit: int = 20) -> list[FraudRingSummary]:
        return self.graph_repo.list_suspicious_rings(limit=limit, skip_hubs=self.skip_hubs)
