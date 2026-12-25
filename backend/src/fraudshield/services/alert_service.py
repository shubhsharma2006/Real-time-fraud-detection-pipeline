"""Component 2 Alerting Service: evaluates risk, velocity, and device/IP fan-out."""

from __future__ import annotations

import logging
import time
from typing import Any

from fraudshield.repositories.alert_repo import AlertRepository
from fraudshield.repositories.cache_repo import CacheRepository
from fraudshield.schemas.alert import AlertResponse
from fraudshield.schemas.detection import HybridDetectionResponse
from fraudshield.schemas.transaction import TransactionRequest

logger = logging.getLogger("fraudshield.alerts")


class AlertingService:
    """Generates deduplicated, atomic alerts and outbox events for scored transactions."""

    def __init__(
        self,
        alert_repo: AlertRepository,
        cache_repo: CacheRepository | None = None,
        cooldown_seconds: int = 300,
        trusted_ips: set[str] | None = None,
        trusted_devices: set[str] | None = None,
    ) -> None:
        self.alert_repo = alert_repo
        self.cache_repo = cache_repo
        self.cooldown_seconds = cooldown_seconds
        self.trusted_ips = trusted_ips or {"127.0.0.1"}
        self.trusted_devices = trusted_devices or set()

    def evaluate_and_record(
        self,
        txn: TransactionRequest,
        response: HybridDetectionResponse,
        velocity_count: int,
        velocity_available: bool,
    ) -> list[AlertResponse]:
        t0 = time.perf_counter()
        cfg = self.alert_repo.get_config()
        candidates: list[dict[str, Any]] = []

        # 1. High-Risk Transaction Alert
        if response.decision in ("REVIEW", "BLOCK") or response.final_risk_score >= cfg.medium_risk_threshold:
            if response.final_risk_score >= cfg.critical_risk_threshold or response.decision == "BLOCK":
                severity = "CRITICAL"
            elif response.final_risk_score >= cfg.high_risk_threshold:
                severity = "HIGH"
            else:
                severity = "MEDIUM"

            candidates.append(
                {
                    "transaction_id": response.transaction_id,
                    "alert_type": "HIGH_RISK_TRANSACTION",
                    "account_id": txn.account_id,
                    "device_id": txn.device_id,
                    "ip_address": txn.ip_address,
                    "severity": severity,
                    "risk_score": response.final_risk_score,
                    "decision": response.decision,
                    "reason": f"Decision={response.decision} with risk score {response.final_risk_score:.2%}",
                    "metadata": {
                        "supervised_score": response.pillars.supervised_score,
                        "anomaly_score": response.pillars.anomaly_score,
                        "rule_score": response.pillars.rule_score,
                        "override_applied": response.pillars.override_applied,
                    },
                }
            )

        # 2. Velocity Spike Alert (reuses Component 1 velocity_count)
        if velocity_available and velocity_count >= cfg.velocity_alert_count:
            candidates.append(
                {
                    "transaction_id": response.transaction_id,
                    "alert_type": "VELOCITY_SPIKE",
                    "account_id": txn.account_id,
                    "device_id": txn.device_id,
                    "ip_address": txn.ip_address,
                    "severity": "HIGH" if velocity_count >= cfg.velocity_alert_count + 3 else "MEDIUM",
                    "risk_score": response.final_risk_score,
                    "decision": response.decision,
                    "reason": f"Velocity spike detected: {velocity_count} txns in window (threshold {cfg.velocity_alert_count})",
                    "metadata": {"velocity_count": velocity_count},
                }
            )

        # 3. Suspicious Device/IP Fan-Out Alert (distinct accounts sharing device or IP)
        dev_fanout = 1
        ip_fanout = 1
        if self.cache_repo is not None:
            try:
                if txn.device_id != "dev_unknown" and txn.device_id not in self.trusted_devices:
                    dev_fanout = self.cache_repo.track_entity_fanout(f"dev:{txn.device_id}", txn.account_id)
                if txn.ip_address != "0.0.0.0" and txn.ip_address not in self.trusted_ips:
                    ip_fanout = self.cache_repo.track_entity_fanout(f"ip:{txn.ip_address}", txn.account_id)
            except Exception as exc:
                logger.warning("Device/IP fan-out tracking degraded: %s", exc)

        max_fanout = max(dev_fanout, ip_fanout)
        if max_fanout >= cfg.shared_device_ip_threshold:
            candidates.append(
                {
                    "transaction_id": response.transaction_id,
                    "alert_type": "SUSPICIOUS_DEVICE_IP",
                    "account_id": txn.account_id,
                    "device_id": txn.device_id,
                    "ip_address": txn.ip_address,
                    "severity": "CRITICAL" if max_fanout >= cfg.shared_device_ip_threshold + 2 else "HIGH",
                    "risk_score": response.final_risk_score,
                    "decision": response.decision,
                    "reason": f"Shared entity fan-out: device_accounts={dev_fanout}, ip_accounts={ip_fanout}",
                    "metadata": {"device_account_fanout": dev_fanout, "ip_account_fanout": ip_fanout},
                }
            )

        # 4. Degraded Mode Alert (if Redis failed during scoring)
        if response.degraded:
            candidates.append(
                {
                    "transaction_id": response.transaction_id,
                    "alert_type": "DEGRADED_FALLBACK",
                    "account_id": txn.account_id,
                    "device_id": txn.device_id,
                    "ip_address": txn.ip_address,
                    "severity": "LOW",
                    "risk_score": response.final_risk_score,
                    "decision": response.decision,
                    "reason": f"Scored in degraded mode: {', '.join(response.degraded_reasons)}",
                    "metadata": {"degraded_reasons": response.degraded_reasons},
                }
            )

        txn_event = {
            "transaction_id": response.transaction_id,
            "account_id": response.account_id,
            "amount_usd": response.amount_usd,
            "currency": response.currency,
            "decision": response.decision,
            "final_risk_score": response.final_risk_score,
            "supervised_score": response.pillars.supervised_score,
            "anomaly_score": response.pillars.anomaly_score,
            "rule_score": response.pillars.rule_score,
            "model_version": response.model_version,
            "degraded": response.degraded,
            "timestamp": response.timestamp.isoformat(),
        }

        alerts = self.alert_repo.save_transaction_and_alerts_atomic(
            txn_event,
            candidates,
            cooldown_seconds=self.cooldown_seconds,
        )
        eval_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        logger.debug("Alert evaluation completed in %sms (generated=%d)", eval_ms, len(alerts))
        return alerts
