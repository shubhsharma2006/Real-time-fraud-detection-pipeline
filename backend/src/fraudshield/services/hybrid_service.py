"""Hybrid Detection Service: orchestrates Feature, Supervised, Anomaly, and Rule engines."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import time
import uuid
from typing import Any, Literal

from fraudshield.core.metrics import metrics_registry
from fraudshield.schemas.detection import (
    HybridDetectionResponse,
    PillarBreakdown,
    TransactionSummary,
)
from fraudshield.schemas.transaction import RawPaymentRequest, TransactionRequest
from fraudshield.services.anomaly_service import AnomalyDetectionService
from fraudshield.services.feature_service import FeatureEngineeringService
from fraudshield.services.rule_service import RuleEngineService
from fraudshield.services.supervised_service import SupervisedMLService
import joblib
from ml.calibrate_fusion import compute_hybrid_scores
from ml.raw_features import transform_raw_payment_features

logger = logging.getLogger("fraudshield.hybrid")


class HybridDetectionService:
    """Layer 3 & 4 Orchestrator: evaluates all 3 engines, fuses scores, and decides."""

    def __init__(
        self,
        artifacts_dir: Path,
        model_version: str,
        feature_service: FeatureEngineeringService,
        supervised_service: SupervisedMLService,
        anomaly_service: AnomalyDetectionService,
        rule_service: RuleEngineService,
        cache_repo: Any | None = None,
        transaction_repo: Any | None = None,
        audit_enqueuer: Any | None = None,
        state_repo: Any | None = None,
        alert_service: Any | None = None,
        graph_service: Any | None = None,
        enterprise_v2_repo: Any | None = None,
    ) -> None:
        self.artifacts_dir = artifacts_dir
        self.model_version = model_version
        self.feature_service = feature_service
        self.supervised_service = supervised_service
        self.anomaly_service = anomaly_service
        self.rule_service = rule_service
        self.cache_repo = cache_repo
        self.transaction_repo = transaction_repo
        self.audit_enqueuer = audit_enqueuer
        self.state_repo = state_repo
        self.alert_service = alert_service
        self.graph_service = graph_service
        self.enterprise_v2_repo = enterprise_v2_repo

        self.fusion_config = self._load_fusion_config(artifacts_dir, model_version)
        self.shadow_version: str | None = None
        self._shadow_sup_model: Any = None
        self._shadow_anom_bundle: Any = None
        self._shadow_fusion_config: dict[str, float] | None = None
        self._raw_sup_model: Any = None
        self._raw_anom_bundle: Any = None
        self._raw_fusion_config: dict[str, float] | None = None
        self._load_raw_models_if_present(artifacts_dir)
        self._in_memory_idempotency: dict[str, HybridDetectionResponse] = {}
        self._in_memory_history: list[TransactionSummary] = []

    def set_shadow_model(self, version: str | None) -> str | None:
        """Attach or disable a silent shadow challenger model alongside the champion."""
        if not version or version.lower() in {"off", "none", "disabled"}:
            self.shadow_version = None
            self._shadow_sup_model = None
            self._shadow_anom_bundle = None
            self._shadow_fusion_config = None
            return None
        shadow_dir = self.artifacts_dir / version
        sup_path = shadow_dir / "supervised_ensemble.joblib"
        anom_path = shadow_dir / "anomaly_detector.joblib"
        if not sup_path.exists() or not anom_path.exists():
            raise FileNotFoundError(f"Shadow model artifacts not found for version '{version}'.")
        self._shadow_sup_model = joblib.load(sup_path)
        self._shadow_anom_bundle = joblib.load(anom_path)
        self._shadow_fusion_config = self._load_fusion_config(self.artifacts_dir, version)
        self.shadow_version = version
        return version

    def _record_shadow_if_enabled(
        self,
        *,
        transaction_id: str,
        features: Any,
        rule_score: float,
        champion_version: str,
        champion_score: float,
        champion_decision: str,
    ) -> None:
        if (
            self.shadow_version is None
            or self._shadow_sup_model is None
            or self._shadow_anom_bundle is None
            or self._shadow_fusion_config is None
            or self.enterprise_v2_repo is None
        ):
            return
        try:
            t0 = time.perf_counter()
            s_sh = float(self._shadow_sup_model.predict_proba(features)[0, 1])
            a_sh = float(self._shadow_anom_bundle.score_samples(features)[0])
            cfg = self._shadow_fusion_config
            sh_score = float(
                compute_hybrid_scores(
                    s_sh,
                    a_sh,
                    rule_score,
                    w_supervised=cfg["w_supervised"],
                    w_anomaly=cfg["w_anomaly"],
                    w_rule=cfg["w_rule"],
                    anomaly_escalation_threshold=cfg["anomaly_escalation_threshold"],
                    anomaly_escalation_scale=cfg["anomaly_escalation_scale"],
                )
            )
            if sh_score < cfg["review_threshold"]:
                sh_dec = "APPROVE"
            elif sh_score < cfg["block_threshold"]:
                sh_dec = "REVIEW"
            else:
                sh_dec = "BLOCK"
            self.enterprise_v2_repo.record_shadow_prediction(
                transaction_id=transaction_id,
                champion_version=champion_version,
                shadow_version=self.shadow_version,
                champion_score=round(champion_score, 6),
                champion_decision=champion_decision,
                shadow_score=round(sh_score, 6),
                shadow_decision=sh_dec,
                latency_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            )
        except Exception as exc:
            logger.debug("Shadow mode evaluation skipped: %s", exc)

    def _load_raw_models_if_present(self, artifacts_dir: Path, raw_version: str = "raw_payment_v1") -> None:
        raw_dir = artifacts_dir / raw_version
        sup_path = raw_dir / "supervised_ensemble.joblib"
        anom_path = raw_dir / "anomaly_detector.joblib"
        if sup_path.exists() and anom_path.exists():
            try:
                self._raw_sup_model = joblib.load(sup_path)
                self._raw_anom_bundle = joblib.load(anom_path)
                self._raw_fusion_config = self._load_fusion_config(artifacts_dir, raw_version)
                logger.info("Loaded trained raw-payment ML models from %s", raw_dir)
            except Exception as exc:
                logger.warning("Failed to load raw-payment ML models (%s); using behavioral fallback", exc)
                self._raw_sup_model = None
                self._raw_anom_bundle = None
                self._raw_fusion_config = None

    def _load_fusion_config(self, artifacts_dir: Path, model_version: str) -> dict[str, float]:
        cfg_path = artifacts_dir / model_version / "fusion_config.json"
        if cfg_path.exists():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            return {
                "w_supervised": float(raw.get("w_supervised", 0.55)),
                "w_anomaly": float(raw.get("w_anomaly", 0.25)),
                "w_rule": float(raw.get("w_rule", 0.20)),
                "review_threshold": float(raw.get("review_threshold", 0.30)),
                "block_threshold": float(raw.get("block_threshold", 0.70)),
                "anomaly_escalation_threshold": float(raw.get("anomaly_escalation_threshold", 0.96)),
                "anomaly_escalation_scale": float(raw.get("anomaly_escalation_scale", 0.72)),
            }
        return {
            "w_supervised": 0.55,
            "w_anomaly": 0.25,
            "w_rule": 0.20,
            "review_threshold": 0.30,
            "block_threshold": 0.70,
            "anomaly_escalation_threshold": 0.96,
            "anomaly_escalation_scale": 0.72,
        }

    def switch_model_version(
        self,
        version: str,
        verify_integrity: bool = True,
        persist_state: bool = True,
    ) -> None:
        """Hot-swap or rollback active model version across all ML services."""
        self.feature_service.load_version(self.artifacts_dir, version)
        self.supervised_service.load_version(self.artifacts_dir, version, verify_integrity)
        self.anomaly_service.load_version(self.artifacts_dir, version, verify_integrity)
        self.fusion_config = self._load_fusion_config(self.artifacts_dir, version)
        self.model_version = version
        if persist_state and self.state_repo is not None:
            self.state_repo.set_active_model_version(version)
            if self.cache_repo is not None:
                try:
                    self.cache_repo.publish_sync("model", version)
                except Exception:
                    pass

    def sync_model_if_stale(self) -> None:
        """Hot-swap model if another replica activated a different version."""
        if self.state_repo is None:
            return
        _, remote_model = self.state_repo.get_state()
        if remote_model != self.model_version and (self.artifacts_dir / remote_model).exists():
            self.switch_model_version(remote_model, verify_integrity=True, persist_state=False)

    def evaluate(self, txn: TransactionRequest, dry_run: bool = False) -> HybridDetectionResponse:
        start = time.perf_counter()
        self.sync_model_if_stale()
        degraded_reasons: list[str] = []

        # 1. Idempotency check (Redis/cache first, DB fallback if cache fails)
        if not dry_run and txn.idempotency_key:
            cached = self._get_idempotent(txn.idempotency_key, degraded_reasons)
            if cached is not None:
                return cached.model_copy(
                    update={
                        "idempotent_replay": True,
                        "degraded": cached.degraded or len(degraded_reasons) > 0,
                        "degraded_reasons": list(dict.fromkeys([*cached.degraded_reasons, *degraded_reasons])),
                    }
                )

        # 2. Build features & velocity context with explicit fallback policy
        amount_usd = self.feature_service.compute_amount_usd(txn)
        features = self.feature_service.build_features(txn)
        if dry_run:
            velocity_count, velocity_available = 1, False
        else:
            velocity_count, velocity_available = self._record_and_get_velocity(
                txn.account_id, txn.device_id, degraded_reasons
            )

        # 3. Evaluate all 3 independent engines
        s_score = self.supervised_service.predict_score(features)
        a_score = self.anomaly_service.predict_score(features)
        rule_res = self.rule_service.evaluate(
            txn,
            amount_usd=amount_usd,
            velocity_count=velocity_count,
            velocity_available=velocity_available,
        )

        # 4. Fuse scores using canonical 3-engine formula (matches ml/calibrate_fusion.py)
        w_s = self.fusion_config["w_supervised"]
        w_a = self.fusion_config["w_anomaly"]
        w_e = self.fusion_config["w_rule"]
        final_score = float(
            compute_hybrid_scores(
                s_score,
                a_score,
                rule_res.rule_score,
                w_supervised=w_s,
                w_anomaly=w_a,
                w_rule=w_e,
                anomaly_escalation_threshold=self.fusion_config["anomaly_escalation_threshold"],
                anomaly_escalation_scale=self.fusion_config["anomaly_escalation_scale"],
            )
        )

        graph_score = 0.0
        graph_ring_detected = False
        if self.graph_service is not None:
            g_res = self.graph_service.evaluate_entity_graph(txn)
            graph_score = float(g_res.graph_risk_score)
            graph_ring_detected = bool(g_res.ring_detected)
            if graph_score > 0.0:
                final_score = float(min(1.0, max(final_score, 0.70 * final_score + 0.30 * graph_score, graph_score if graph_ring_detected else 0.0)))

        # 5. Apply authorized overrides & threshold decision
        override_applied: str | None = None
        decision: Literal["APPROVE", "REVIEW", "BLOCK"]
        if rule_res.override_decision == "BLOCK":
            decision = "BLOCK"
            final_score = max(final_score, 0.95)
            override_applied = f"FORCE_BLOCK:{rule_res.override_rule_id}"
        elif rule_res.override_decision == "APPROVE":
            decision = "APPROVE"
            override_applied = f"FORCE_APPROVE:{rule_res.override_rule_id}"
        elif rule_res.override_decision == "REVIEW":
            decision = "REVIEW"
            override_applied = f"FORCE_REVIEW:{rule_res.override_rule_id}"
        else:
            if final_score < self.fusion_config["review_threshold"]:
                decision = "APPROVE"
            elif final_score < self.fusion_config["block_threshold"]:
                decision = "REVIEW"
            else:
                decision = "BLOCK"

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        now = datetime.now(timezone.utc)
        txn_id = str(uuid.uuid4())

        response = HybridDetectionResponse(
            transaction_id=txn_id,
            idempotency_key=txn.idempotency_key,
            idempotent_replay=False,
            decision=decision,
            final_risk_score=round(final_score, 6),
            amount_usd=round(amount_usd, 2),
            currency=txn.currency,
            account_id=txn.account_id,
            pillars=PillarBreakdown(
                supervised_score=round(s_score, 6),
                anomaly_score=round(a_score, 6),
                rule_score=round(rule_res.rule_score, 6),
                weights={"supervised": w_s, "anomaly": w_a, "rule": w_e},
                triggered_rules=rule_res.triggered_rules,
                override_applied=override_applied,
                velocity_available=velocity_available,
                graph_score=round(graph_score, 6),
                graph_ring_detected=graph_ring_detected,
            ),
            model_version=self.model_version,
            latency_ms=latency_ms,
            timestamp=now,
            degraded=len(degraded_reasons) > 0,
            degraded_reasons=degraded_reasons,
        )

        if dry_run:
            return response

        self._record_shadow_if_enabled(
            transaction_id=txn_id,
            features=features,
            rule_score=rule_res.rule_score,
            champion_version=self.model_version,
            champion_score=final_score,
            champion_decision=decision,
        )

        # 6. Cache idempotency, persist/enqueue audit durably, record metrics
        if txn.idempotency_key:
            self._set_idempotent(txn.idempotency_key, response, degraded_reasons)

        response = response.model_copy(
            update={
                "degraded": len(degraded_reasons) > 0,
                "degraded_reasons": degraded_reasons,
            }
        )
        enqueued_async = self._persist_or_enqueue_audit(
            response,
            txn=txn,
            features_dict=features.iloc[0].to_dict(),
            velocity_count=velocity_count,
            velocity_available=velocity_available,
            degraded_reasons=degraded_reasons,
        )
        if not enqueued_async and self.alert_service is not None:
            # Synchronous fallback when Redis/queue is unavailable so zero alerts are lost
            self.alert_service.evaluate_and_record(
                txn=txn,
                response=response,
                velocity_count=velocity_count,
                velocity_available=velocity_available,
            )
        if not enqueued_async and self.graph_service is not None:
            self.graph_service.record_transaction(txn, is_fraud=(response.decision == "BLOCK"))
        response = response.model_copy(
            update={
                "degraded": len(degraded_reasons) > 0,
                "degraded_reasons": degraded_reasons,
            }
        )
        metrics_registry.record_prediction(decision, latency_ms, degraded=response.degraded)
        return response

    def list_recent_transactions(self, limit: int = 50, offset: int = 0) -> tuple[list[TransactionSummary], int]:
        if self.transaction_repo is not None:
            return self.transaction_repo.list_transactions(limit=limit, offset=offset)
        total = len(self._in_memory_history)
        sliced = list(reversed(self._in_memory_history))[offset : offset + limit]
        return sliced, total

    def _get_idempotent(
        self, key: str, degraded_reasons: list[str]
    ) -> HybridDetectionResponse | None:
        if self.cache_repo is not None:
            try:
                raw = self.cache_repo.get_idempotent(key)
                if raw:
                    return HybridDetectionResponse.model_validate_json(raw)
            except Exception as exc:
                metrics_registry.record_redis_error()
                logger.warning("Cache idempotency read failed, falling back to DB: %s", exc)
                if "redis_idempotency_db_fallback" not in degraded_reasons:
                    degraded_reasons.append("redis_idempotency_db_fallback")
                if self.transaction_repo is not None:
                    return self.transaction_repo.get_by_idempotency_key(key)
            return None
        return self._in_memory_idempotency.get(key)

    def _set_idempotent(
        self, key: str, resp: HybridDetectionResponse, degraded_reasons: list[str]
    ) -> None:
        if self.cache_repo is not None:
            try:
                self.cache_repo.set_idempotent(key, resp.model_dump_json())
            except Exception as exc:
                metrics_registry.record_redis_error()
                logger.warning("Cache idempotency write failed: %s", exc)
                if "redis_idempotency_write_skipped" not in degraded_reasons:
                    degraded_reasons.append("redis_idempotency_write_skipped")
        else:
            self._in_memory_idempotency[key] = resp

    def _record_and_get_velocity(
        self, account_id: str, device_id: str, degraded_reasons: list[str]
    ) -> tuple[int, bool]:
        if self.cache_repo is not None:
            try:
                acct_cnt = self.cache_repo.increment_velocity(f"acct:{account_id}")
                dev_cnt = self.cache_repo.increment_velocity(f"dev:{device_id}")
                return max(acct_cnt, dev_cnt), True
            except Exception as exc:
                metrics_registry.record_redis_error()
                logger.warning("Velocity cache unavailable, continuing in degraded mode: %s", exc)
                if "redis_velocity_unavailable" not in degraded_reasons:
                    degraded_reasons.append("redis_velocity_unavailable")
                return 0, False
        return 1, True

    def _persist_or_enqueue_audit(
        self,
        resp: HybridDetectionResponse,
        txn: TransactionRequest | None = None,
        features_dict: dict[str, Any] | None = None,
        velocity_count: int = 1,
        velocity_available: bool = True,
        degraded_reasons: list[str] | None = None,
    ) -> bool:
        """Enqueue audit + alert evaluation asynchronously. Returns True if queued async."""
        summary = TransactionSummary(
            transaction_id=resp.transaction_id,
            timestamp=resp.timestamp,
            account_id=resp.account_id,
            amount_usd=resp.amount_usd,
            currency=resp.currency,
            decision=resp.decision,
            final_risk_score=resp.final_risk_score,
            supervised_score=resp.pillars.supervised_score,
            anomaly_score=resp.pillars.anomaly_score,
            rule_score=resp.pillars.rule_score,
            model_version=resp.model_version,
        )
        self._in_memory_history.append(summary)
        payload = resp.model_dump(mode="json")
        payload["device_id"] = txn.device_id if txn is not None else "dev_unknown"
        if features_dict is not None:
            payload["features"] = features_dict
        if txn is not None:
            payload["alert_context"] = {
                "txn": txn.model_dump(mode="json"),
                "velocity_count": velocity_count,
                "velocity_available": velocity_available,
            }
        if self.audit_enqueuer is not None:
            self.audit_enqueuer.enqueue(payload)
            return True
        if self.cache_repo is not None:
            try:
                self.cache_repo.enqueue_audit(payload)
                return True
            except Exception as exc:
                metrics_registry.record_redis_error()
                logger.warning("Audit stream enqueue failed, persisting synchronously to DB: %s", exc)
                if degraded_reasons is not None and "redis_audit_sync_fallback" not in degraded_reasons:
                    degraded_reasons.append("redis_audit_sync_fallback")
                if self.transaction_repo is not None:
                    self.transaction_repo.save_detection(payload)
                return False
        if self.transaction_repo is not None:
            self.transaction_repo.save_detection(payload)
        return False

    def evaluate_raw(self, raw_txn: RawPaymentRequest) -> HybridDetectionResponse:
        """Evaluate a raw payment-gateway transaction (ML-02 & ML-09) without PCA V1..V28."""
        start = time.perf_counter()
        self.sync_model_if_stale()
        degraded_reasons: list[str] = []

        if raw_txn.idempotency_key:
            cached = self._get_idempotent(raw_txn.idempotency_key, degraded_reasons)
            if cached is not None:
                return cached.model_copy(
                    update={
                        "idempotent_replay": True,
                        "degraded": cached.degraded or len(degraded_reasons) > 0,
                        "degraded_reasons": list(dict.fromkeys([*cached.degraded_reasons, *degraded_reasons])),
                    }
                )

        velocity_count, velocity_available = self._record_and_get_velocity(
            raw_txn.account_id, raw_txn.device_id, degraded_reasons
        )
        raw_df = transform_raw_payment_features(
            amount=raw_txn.Amount,
            currency=raw_txn.currency,
            timestamp_utc=raw_txn.timestamp_utc,
            acct_tx_count_5m=velocity_count if velocity_available else 1,
            payment_method=raw_txn.payment_method,
            customer_tier=raw_txn.customer_tier,
        )
        row = raw_df.iloc[0]
        amount_usd = float(row["amount_usd"])
        utc_hour = int(row["utc_hour"])

        # Use trained raw_payment_v1 ML models when available; fall back to behavioral heuristic otherwise
        raw_supervised = 0.0
        raw_anomaly = 0.0
        used_ml = False
        if self._raw_sup_model is not None and self._raw_anom_bundle is not None:
            try:
                raw_supervised = float(self._raw_sup_model.predict_proba(raw_df)[0, 1])
                raw_anomaly = float(self._raw_anom_bundle.score_samples(raw_df)[0])
                used_ml = True
            except Exception as exc:
                logger.warning("raw_payment_v1 inference failed; falling back to behavioral risk: %s", exc)

        if not used_ml:
            raw_supervised = min(
                1.0,
                0.35 * float(row["payment_method_risk"])
                + (0.25 if row["is_night_utc"] == 1.0 and amount_usd > 1500.0 else 0.0)
                + (0.30 if velocity_available and velocity_count >= 5 else 0.0)
                + (0.20 if amount_usd > 5000.0 else 0.0),
            )

        # Build a proxy TransactionRequest only for RuleEngineService deterministic checks
        proxy_txn = TransactionRequest(
            idempotency_key=raw_txn.idempotency_key,
            Time=float(utc_hour * 3600),
            Amount=raw_txn.Amount,
            currency=raw_txn.currency,
            account_id=raw_txn.account_id,
            device_id=raw_txn.device_id,
            payment_method=raw_txn.payment_method,
            merchant_id=raw_txn.merchant_id,
            ip_address=raw_txn.ip_address,
            customer_tier=raw_txn.customer_tier,
            **{f"V{i}": 0.0 for i in range(1, 29)},
        )
        rule_res = self.rule_service.evaluate(
            proxy_txn,
            amount_usd=amount_usd,
            velocity_count=velocity_count,
            velocity_available=velocity_available,
        )

        if used_ml and self._raw_fusion_config is not None:
            cfg_r = self._raw_fusion_config
            w_s_r, w_a_r, w_e_r = cfg_r["w_supervised"], cfg_r["w_anomaly"], cfg_r["w_rule"]
            final_score = float(
                compute_hybrid_scores(
                    raw_supervised,
                    raw_anomaly,
                    rule_res.rule_score,
                    w_supervised=w_s_r,
                    w_anomaly=w_a_r,
                    w_rule=w_e_r,
                    anomaly_escalation_threshold=cfg_r["anomaly_escalation_threshold"],
                    anomaly_escalation_scale=cfg_r["anomaly_escalation_scale"],
                )
            )
            pillars_weights = {"supervised": w_s_r, "anomaly": w_a_r, "rule": w_e_r}
        else:
            final_score = float(min(1.0, max(0.0, 0.50 * raw_supervised + 0.50 * rule_res.rule_score)))
            pillars_weights = {"supervised": 0.50, "anomaly": 0.0, "rule": 0.50}
        graph_score = 0.0
        graph_ring_detected = False
        if self.graph_service is not None:
            g_res = self.graph_service.evaluate_entity_graph(proxy_txn)
            graph_score = float(g_res.graph_risk_score)
            graph_ring_detected = bool(g_res.ring_detected)
            if graph_score > 0.0:
                final_score = float(min(1.0, max(final_score, 0.70 * final_score + 0.30 * graph_score, graph_score if graph_ring_detected else 0.0)))

        # Enterprise v2: Device, IP & Session ATO risk enrichment
        ato_boost = 0.0
        if raw_txn.is_vpn_or_proxy:
            ato_boost += 0.18
        if raw_txn.device_age_hours < 24.0:
            ato_boost += 0.15
        if raw_txn.impossible_travel_kmh > 900.0:
            ato_boost += 0.35
        if ato_boost > 0.0:
            final_score = float(min(1.0, final_score + ato_boost))

        override_applied: str | None = None
        decision: Literal["APPROVE", "REVIEW", "CHALLENGE", "BLOCK"]
        if rule_res.override_decision == "BLOCK":
            decision = "BLOCK"
            final_score = max(final_score, 0.95)
            override_applied = f"FORCE_BLOCK:{rule_res.override_rule_id}"
        elif rule_res.override_decision == "APPROVE":
            decision = "APPROVE"
            override_applied = f"FORCE_APPROVE:{rule_res.override_rule_id}"
        elif rule_res.override_decision == "REVIEW":
            decision = "REVIEW"
            override_applied = f"FORCE_REVIEW:{rule_res.override_rule_id}"
        else:
            if final_score < self.fusion_config["review_threshold"]:
                decision = "APPROVE"
            elif final_score < self.fusion_config["block_threshold"]:
                decision = "REVIEW"
            else:
                decision = "BLOCK"

        txn_id = str(uuid.uuid4())
        step_up_required = False
        challenge_id: str | None = None
        if raw_txn.step_up_enabled and decision == "REVIEW":
            decision = "CHALLENGE"
            step_up_required = True
            if self.enterprise_v2_repo is not None:
                challenge_id = self.enterprise_v2_repo.create_challenge(
                    txn_id, raw_txn.account_id, method="3DS2"
                )

        latency_ms = round((time.perf_counter() - start) * 1000.0, 3)
        response = HybridDetectionResponse(
            transaction_id=txn_id,
            idempotency_key=raw_txn.idempotency_key,
            idempotent_replay=False,
            decision=decision,
            final_risk_score=round(final_score, 6),
            amount_usd=round(amount_usd, 2),
            currency=raw_txn.currency,
            account_id=raw_txn.account_id,
            pillars=PillarBreakdown(
                supervised_score=round(raw_supervised, 6),
                anomaly_score=round(raw_anomaly, 6),
                rule_score=round(rule_res.rule_score, 6),
                weights=pillars_weights,
                triggered_rules=rule_res.triggered_rules,
                override_applied=override_applied,
                velocity_available=velocity_available,
                graph_score=round(graph_score, 6),
                graph_ring_detected=graph_ring_detected,
            ),
            model_version="raw_payment_v1",
            latency_ms=latency_ms,
            timestamp=datetime.now(timezone.utc),
            degraded=len(degraded_reasons) > 0,
            degraded_reasons=degraded_reasons,
            step_up_required=step_up_required,
            challenge_id=challenge_id,
        )

        self._record_shadow_if_enabled(
            transaction_id=txn_id,
            features=raw_df,
            rule_score=rule_res.rule_score,
            champion_version="raw_payment_v1",
            champion_score=final_score,
            champion_decision=decision,
        )

        if raw_txn.idempotency_key:
            self._set_idempotent(raw_txn.idempotency_key, response, degraded_reasons)

        enqueued_async = self._persist_or_enqueue_audit(
            response,
            txn=proxy_txn,
            features_dict=row.to_dict(),
            velocity_count=velocity_count,
            velocity_available=velocity_available,
            degraded_reasons=degraded_reasons,
        )
        if not enqueued_async and self.alert_service is not None:
            self.alert_service.evaluate_and_record(
                txn=proxy_txn,
                response=response,
                velocity_count=velocity_count,
                velocity_available=velocity_available,
            )
        metrics_registry.record_prediction(decision, latency_ms, degraded=response.degraded)
        return response
