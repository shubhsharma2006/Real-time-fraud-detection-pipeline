"""Application service container & FastAPI dependency providers."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from fraudshield.core.config import Settings, get_settings
from fraudshield.models.base import build_engine, init_db
from fraudshield.repositories.alert_repo import AlertRepository
from fraudshield.repositories.cache_repo import (
    CacheRepository,
    InMemoryCacheRepository,
    RedisCacheRepository,
)
from fraudshield.repositories.case_repo import CaseRepository
from fraudshield.repositories.enterprise_v2_repo import EnterpriseV2Repository
from fraudshield.repositories.explanation_repo import ExplanationRepository
from fraudshield.repositories.graph_repo import GraphRepository
from fraudshield.repositories.rule_repo import RuleRepository
from fraudshield.repositories.state_repo import SystemStateRepository
from fraudshield.repositories.transaction_repo import TransactionRepository
from fraudshield.repositories.user_repo import UserRepository
from fraudshield.services.alert_service import AlertingService
from fraudshield.services.anomaly_service import AnomalyDetectionService
from fraudshield.services.dlq_service import DLQReplayService
from fraudshield.services.explainer_service import ExplainerService
from fraudshield.services.feature_service import FeatureEngineeringService
from fraudshield.services.graph_service import GraphService
from fraudshield.services.hybrid_service import HybridDetectionService
from fraudshield.services.rule_service import RuleEngineService
from fraudshield.services.sse_broadcaster import SSEBroadcaster
from fraudshield.services.supervised_service import SupervisedMLService
from fraudshield.workers.audit_worker import AuditWorker
from fraudshield.workers.outbox_publisher import OutboxPublisher


@dataclass
class ServiceContainer:
    """Holds initialized repositories, detection services, and background worker."""

    settings: Settings
    cache_repo: CacheRepository
    transaction_repo: TransactionRepository
    rule_repo: RuleRepository
    state_repo: SystemStateRepository
    user_repo: UserRepository
    alert_repo: AlertRepository
    case_repo: CaseRepository
    enterprise_v2_repo: EnterpriseV2Repository
    explanation_repo: ExplanationRepository
    graph_repo: GraphRepository
    feature_service: FeatureEngineeringService
    supervised_service: SupervisedMLService
    anomaly_service: AnomalyDetectionService
    rule_service: RuleEngineService
    alert_service: AlertingService
    explainer_service: ExplainerService
    graph_service: GraphService
    hybrid_service: HybridDetectionService
    dlq_service: DLQReplayService
    outbox_publisher: OutboxPublisher
    sse_broadcaster: SSEBroadcaster
    audit_worker: AuditWorker | None = None


def build_container(settings: Settings | None = None) -> ServiceContainer:
    cfg = settings or get_settings()

    engine = build_engine(cfg)
    session_factory = init_db(engine)
    txn_repo = TransactionRepository(session_factory)
    rule_repo = RuleRepository(session_factory)
    state_repo = SystemStateRepository(session_factory, default_model_version=cfg.ACTIVE_MODEL_VERSION)
    user_repo = UserRepository(session_factory)
    user_repo.seed_bootstrap_users(cfg)
    alert_repo = AlertRepository(session_factory)
    case_repo = CaseRepository(session_factory)
    enterprise_v2_repo = EnterpriseV2Repository(session_factory, case_repo=case_repo)
    explanation_repo = ExplanationRepository(session_factory)
    graph_repo = GraphRepository(session_factory)

    if cfg.LOCAL_MODE:
        cache_repo: CacheRepository = InMemoryCacheRepository(
            default_ttl=cfg.IDEMPOTENCY_TTL_SECONDS,
            default_window=cfg.VELOCITY_WINDOW_SECONDS,
        )
    else:
        cache_repo = RedisCacheRepository(
            redis_url=cfg.REDIS_URL,
            default_ttl=cfg.IDEMPOTENCY_TTL_SECONDS,
            default_window=cfg.VELOCITY_WINDOW_SECONDS,
        )

    feature_svc = FeatureEngineeringService(cfg.ARTIFACTS_DIR, cfg.ACTIVE_MODEL_VERSION)
    sup_svc = SupervisedMLService(
        cfg.ARTIFACTS_DIR,
        cfg.ACTIVE_MODEL_VERSION,
        verify_integrity=cfg.VERIFY_ARTIFACT_CHECKSUMS,
    )
    anom_svc = AnomalyDetectionService(
        cfg.ARTIFACTS_DIR,
        cfg.ACTIVE_MODEL_VERSION,
        verify_integrity=cfg.VERIFY_ARTIFACT_CHECKSUMS,
    )
    rule_svc = RuleEngineService(rule_repo=rule_repo, state_repo=state_repo, cache_repo=cache_repo)
    explainer_svc = ExplainerService(supervised_service=sup_svc, anomaly_service=anom_svc)
    graph_svc = GraphService(
        graph_repo=graph_repo,
        trusted_shared_ips=cfg.TRUSTED_SHARED_IPS,
        trusted_shared_devices=cfg.TRUSTED_SHARED_DEVICES,
    )
    alert_svc = AlertingService(
        alert_repo=alert_repo,
        cache_repo=cache_repo,
        cooldown_seconds=cfg.ALERT_COOLDOWN_SECONDS,
        trusted_ips=set(cfg.TRUSTED_SHARED_IPS),
        trusted_devices=set(cfg.TRUSTED_SHARED_DEVICES),
    )
    hybrid_svc = HybridDetectionService(
        artifacts_dir=cfg.ARTIFACTS_DIR,
        model_version=cfg.ACTIVE_MODEL_VERSION,
        feature_service=feature_svc,
        supervised_service=sup_svc,
        anomaly_service=anom_svc,
        rule_service=rule_svc,
        cache_repo=cache_repo,
        transaction_repo=txn_repo,
        state_repo=state_repo,
        alert_service=alert_svc,
        graph_service=graph_svc,
        enterprise_v2_repo=enterprise_v2_repo,
    )
    dlq_svc = DLQReplayService(
        cache_repo=cache_repo,
        transaction_repo=txn_repo,
        session_factory=session_factory,
    )
    outbox_pub = OutboxPublisher(alert_repo=alert_repo, cache_repo=cache_repo)
    sse_broadcaster = SSEBroadcaster(
        cache_repo=cache_repo,
        alert_repo=alert_repo,
        max_connections=cfg.MAX_SSE_CONNECTIONS,
    )
    audit_worker = (
        AuditWorker(
            cache_repo=cache_repo,
            transaction_repo=txn_repo,
            alert_service=alert_svc,
            explainer_service=explainer_svc,
            explanation_repo=explanation_repo,
            graph_service=graph_svc,
        )
        if cfg.LOCAL_MODE
        else None
    )

    return ServiceContainer(
        settings=cfg,
        cache_repo=cache_repo,
        transaction_repo=txn_repo,
        rule_repo=rule_repo,
        state_repo=state_repo,
        user_repo=user_repo,
        alert_repo=alert_repo,
        case_repo=case_repo,
        enterprise_v2_repo=enterprise_v2_repo,
        explanation_repo=explanation_repo,
        graph_repo=graph_repo,
        feature_service=feature_svc,
        supervised_service=sup_svc,
        anomaly_service=anom_svc,
        rule_service=rule_svc,
        alert_service=alert_svc,
        explainer_service=explainer_svc,
        graph_service=graph_svc,
        hybrid_service=hybrid_svc,
        dlq_service=dlq_svc,
        outbox_publisher=outbox_pub,
        sse_broadcaster=sse_broadcaster,
        audit_worker=audit_worker,
    )


def get_container(request: Request) -> ServiceContainer:
    return request.app.state.container
