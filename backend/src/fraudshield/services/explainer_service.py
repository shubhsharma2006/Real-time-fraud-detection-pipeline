"""Explainable AI Service: TreeSHAP ensemble attributions, anomaly deviations, and reason codes."""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

import numpy as np
import pandas as pd

from fraudshield.schemas.detection import TriggeredRuleDetail
from fraudshield.schemas.explanation import (
    AnomalyDriver,
    FeatureContribution,
    TransactionExplanationResponse,
)
from fraudshield.services.anomaly_service import AnomalyDetectionService
from fraudshield.services.supervised_service import SupervisedMLService
from ml.features import FEATURE_ORDER

logger = logging.getLogger("fraudshield.explainer")


class ExplainerService:
    """Computes per-transaction SHAP feature attributions + anomaly & rule reasons."""

    def __init__(
        self,
        supervised_service: SupervisedMLService,
        anomaly_service: AnomalyDetectionService,
    ) -> None:
        self.supervised_service = supervised_service
        self.anomaly_service = anomaly_service
        self._rf_explainer: Any = None
        self._hgb_explainer: Any = None
        self._explainer_version: str = ""
        self.reload()

    def reload(self) -> None:
        """Initialize TreeExplainer instances once per loaded model version."""
        self._rf_explainer = None
        self._hgb_explainer = None
        self._explainer_version = self.supervised_service.model_version

        try:
            import shap

            cal = getattr(self.supervised_service.model, "calibrated_classifiers_", [None])[0]
            est = getattr(cal, "estimator", None)
            named = getattr(est, "named_estimators_", {})
            if "rf" in named:
                self._rf_explainer = shap.TreeExplainer(named["rf"])
            if "hgb" in named:
                self._hgb_explainer = shap.TreeExplainer(named["hgb"])
        except Exception as exc:
            logger.warning("TreeExplainer initialization fell back to heuristic mode: %s", exc)

    def _compute_shap_vector(self, features: pd.DataFrame) -> tuple[np.ndarray, float, Literal["tree_shap", "heuristic_fallback"]]:
        if self._explainer_version != self.supervised_service.model_version:
            self.reload()

        n_feat = features.shape[1]
        if self._rf_explainer is not None or self._hgb_explainer is not None:
            try:
                combined = np.zeros(n_feat, dtype=float)
                base_val = 0.0
                weight_sum = 0.0

                if self._rf_explainer is not None:
                    sv_rf = self._rf_explainer.shap_values(features)
                    arr_rf = np.asarray(sv_rf)
                    if arr_rf.ndim == 3:
                        # (n_samples, n_features, 2) -> class 1
                        vals_rf = arr_rf[0, :, 1]
                    elif isinstance(sv_rf, list) and len(sv_rf) == 2:
                        vals_rf = np.asarray(sv_rf[1])[0]
                    else:
                        vals_rf = arr_rf[0]
                    combined += 0.45 * vals_rf
                    ev = self._rf_explainer.expected_value
                    ev_arr = np.asarray(ev).ravel()
                    base_val += 0.45 * float(ev_arr[1] if len(ev_arr) > 1 else ev_arr[0])
                    weight_sum += 0.45

                if self._hgb_explainer is not None:
                    sv_hgb = self._hgb_explainer.shap_values(features)
                    arr_hgb = np.asarray(sv_hgb)
                    if arr_hgb.ndim == 3:
                        vals_hgb = arr_hgb[0, :, 1]
                    elif isinstance(sv_hgb, list) and len(sv_hgb) == 2:
                        vals_hgb = np.asarray(sv_hgb[1])[0]
                    else:
                        vals_hgb = arr_hgb[0]
                    # HGB outputs log-odds; scale gently to align with probability space
                    combined += 0.55 * (vals_hgb * 0.1)
                    ev_h = self._hgb_explainer.expected_value
                    ev_h_arr = np.asarray(ev_h).ravel()
                    base_val += 0.55 * float(1.0 / (1.0 + np.exp(-(ev_h_arr[1] if len(ev_h_arr) > 1 else ev_h_arr[0]))))
                    weight_sum += 0.55

                if weight_sum > 0:
                    return combined / weight_sum, float(base_val / weight_sum), "tree_shap"
            except Exception as exc:
                logger.warning("SHAP computation failed, using heuristic fallback: %s", exc)

        # Deterministic fallback using scaled feature magnitudes
        scaler = getattr(self.anomaly_service.bundle, "scaler", None)
        if scaler is not None:
            z = np.asarray(scaler.transform(features))[0] * 0.05
        else:
            z = features.to_numpy()[0] * 0.01
        return z, 0.02, "heuristic_fallback"

    def explain(
        self,
        transaction_id: str,
        features: pd.DataFrame,
        decision: Literal["APPROVE", "REVIEW", "BLOCK"],
        final_risk_score: float,
        triggered_rules: list[TriggeredRuleDetail] | None = None,
        top_k: int = 10,
    ) -> TransactionExplanationResponse:
        t0 = time.perf_counter()
        ordered = features[FEATURE_ORDER]
        shap_vals, base_val, exp_type = self._compute_shap_vector(ordered)
        row_vals = ordered.iloc[0].to_dict()

        contribs: list[FeatureContribution] = []
        for idx, fname in enumerate(FEATURE_ORDER):
            sv = float(shap_vals[idx])
            contribs.append(
                FeatureContribution(
                    feature=fname,
                    value=round(float(row_vals[fname]), 4),
                    shap_value=round(sv, 6),
                    direction="INCREASES_RISK" if sv >= 0 else "DECREASES_RISK",
                )
            )
        contribs.sort(key=lambda c: abs(c.shap_value), reverse=True)
        top_features = contribs[:top_k]

        # Anomaly deviations from legitimate RobustScaler baseline
        anomaly_drivers: list[AnomalyDriver] = []
        scaler = getattr(self.anomaly_service.bundle, "scaler", None)
        if scaler is not None:
            z_vals = np.asarray(scaler.transform(ordered))[0]
            for idx, fname in enumerate(FEATURE_ORDER):
                anomaly_drivers.append(
                    AnomalyDriver(
                        feature=fname,
                        value=round(float(row_vals[fname]), 4),
                        deviation_z=round(float(z_vals[idx]), 3),
                    )
                )
            anomaly_drivers.sort(key=lambda a: abs(a.deviation_z), reverse=True)
            anomaly_drivers = anomaly_drivers[:5]

        # Human-readable reason codes
        reasons: list[str] = []
        for fc in top_features[:3]:
            if abs(fc.shap_value) > 0.001:
                verb = "increased" if fc.shap_value > 0 else "decreased"
                reasons.append(
                    f"{fc.feature} ({fc.value}) {verb} supervised fraud risk ({fc.shap_value:+.4f})"
                )
        for ad in anomaly_drivers[:2]:
            if abs(ad.deviation_z) >= 2.0:
                reasons.append(
                    f"{ad.feature} ({ad.value}) deviated {ad.deviation_z:+.2f}x from normal baseline"
                )
        for r in triggered_rules or []:
            reasons.append(f"Rule {r.rule_id}: {r.reason}")
        if not reasons:
            reasons.append("Transaction features align closely with legitimate baseline behavior.")

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return TransactionExplanationResponse(
            transaction_id=transaction_id,
            decision=decision,
            final_risk_score=final_risk_score,
            base_value=round(base_val, 6),
            explainer_type=exp_type,
            top_features=top_features,
            anomaly_drivers=anomaly_drivers,
            reason_codes=reasons,
            triggered_rules=triggered_rules or [],
            model_version=self.supervised_service.model_version,
            cached=False,
            latency_ms=latency_ms,
        )

    def explain_raw(
        self,
        transaction_id: str,
        raw_features: dict[str, Any],
        decision: Literal["APPROVE", "REVIEW", "BLOCK"],
        final_risk_score: float,
        triggered_rules: list[TriggeredRuleDetail] | None = None,
        model_version: str = "raw_payment_v1",
    ) -> TransactionExplanationResponse:
        """Explain a raw_payment_v1 transaction using behavioral and rule factors (non-PCA)."""
        t0 = time.perf_counter()
        amount_usd = float(raw_features.get("amount_usd", 0.0))
        is_night = float(raw_features.get("is_night_utc", 0.0)) == 1.0
        tx_cnt = float(raw_features.get("acct_tx_count_5m", 1.0))
        pm_risk = float(raw_features.get("payment_method_risk", 0.25))

        raw_weights: list[tuple[str, float, float]] = [
            ("payment_method_risk", pm_risk, 0.35 * pm_risk),
            ("amount_usd", amount_usd, 0.20 if amount_usd > 5000.0 else 0.0),
            ("is_night_utc", float(raw_features.get("is_night_utc", 0.0)), 0.25 if (is_night and amount_usd > 1500.0) else 0.0),
            ("acct_tx_count_5m", tx_cnt, 0.30 if tx_cnt >= 5.0 else 0.0),
            ("utc_hour", float(raw_features.get("utc_hour", 0.0)), 0.0),
            ("is_weekend", float(raw_features.get("is_weekend", 0.0)), 0.0),
            ("customer_tier_code", float(raw_features.get("customer_tier_code", 0.0)), 0.0),
        ]
        contribs = [
            FeatureContribution(
                feature=name,
                value=round(val, 4),
                shap_value=round(contrib, 6),
                direction="INCREASES_RISK" if contrib >= 0 else "DECREASES_RISK",
            )
            for name, val, contrib in raw_weights
        ]
        contribs.sort(key=lambda c: abs(c.shap_value), reverse=True)

        reasons: list[str] = []
        if pm_risk >= 0.5:
            reasons.append(f"Elevated payment_method_risk ({pm_risk:.2f}) contributed to behavioral risk")
        if amount_usd > 5000.0:
            reasons.append(f"High transaction amount (${amount_usd:,.2f} USD) increased risk")
        if is_night and amount_usd > 1500.0:
            reasons.append(f"Off-hours UTC transaction ({int(raw_features.get('utc_hour', 0)):02d}:00 UTC) with high amount")
        if tx_cnt >= 5.0:
            reasons.append(f"Velocity spike: {int(tx_cnt)} transactions in 5m window")
        for r in triggered_rules or []:
            reasons.append(f"Rule {r.rule_id}: {r.reason}")
        if not reasons:
            reasons.append("Raw payment attributes align with baseline risk profile.")

        anomaly_drivers = [
            AnomalyDriver(feature="amount_usd", value=round(amount_usd, 2), deviation_z=round(amount_usd / 1000.0, 3)),
            AnomalyDriver(feature="acct_tx_count_5m", value=round(tx_cnt, 1), deviation_z=round(max(0.0, tx_cnt - 1.0), 3)),
        ]

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        return TransactionExplanationResponse(
            transaction_id=transaction_id,
            decision=decision,
            final_risk_score=final_risk_score,
            base_value=0.0,
            explainer_type="heuristic_fallback",
            top_features=contribs,
            anomaly_drivers=anomaly_drivers,
            reason_codes=reasons,
            triggered_rules=triggered_rules or [],
            model_version=model_version,
            cached=False,
            latency_ms=latency_ms,
        )
