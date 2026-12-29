export type Decision = "APPROVE" | "REVIEW" | "BLOCK";

export interface TriggeredRuleDetail {
  rule_id: string;
  name: string;
  action: "SCORE_BOOST" | "FORCE_REVIEW" | "FORCE_BLOCK" | "FORCE_APPROVE";
  risk_contribution: number;
  reason: string;
}

export interface PillarBreakdown {
  supervised_score: number;
  anomaly_score: number;
  rule_score: number;
  weights: Record<string, number>;
  triggered_rules: TriggeredRuleDetail[];
  override_applied: string | null;
}

export interface HybridDetectionResponse {
  transaction_id: string;
  idempotency_key: string | null;
  idempotent_replay: boolean;
  decision: Decision;
  final_risk_score: number;
  amount_usd: number;
  currency: string;
  account_id: string;
  pillars: PillarBreakdown;
  model_version: string;
  latency_ms: number;
  timestamp: string;
}

export interface TransactionSummary {
  transaction_id: string;
  timestamp: string;
  account_id: string;
  amount_usd: number;
  currency: string;
  decision: Decision;
  final_risk_score: number;
  supervised_score: number;
  anomaly_score: number;
  rule_score: number;
  model_version: string;
}

export interface PaginatedTransactions {
  items: TransactionSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface TransactionRequestPayload {
  idempotency_key?: string;
  Time: number;
  Amount: number;
  currency: string;
  account_id: string;
  device_id: string;
  payment_method: string;
  merchant_id: string;
  ip_address: string;
  customer_tier: "standard" | "premium" | "enterprise";
  [key: string]: string | number | undefined;
}

export interface FraudRule {
  rule_id: string;
  name: string;
  description: string;
  condition_type: "AMOUNT_USD_GT" | "ODD_HOUR_AND_AMOUNT_GT" | "VELOCITY_COUNT_GT" | "BLOCKLIST_ENTITY";
  threshold: number;
  extra_param: number | null;
  risk_weight: number;
  action: "SCORE_BOOST" | "FORCE_REVIEW" | "FORCE_BLOCK" | "FORCE_APPROVE";
  allow_override: boolean;
  priority: number;
  enabled: boolean;
  updated_at: string;
}

export interface RuleCreatePayload {
  rule_id: string;
  name: string;
  description: string;
  condition_type: FraudRule["condition_type"];
  threshold: number;
  extra_param?: number | null;
  risk_weight: number;
  action: FraudRule["action"];
  allow_override: boolean;
  priority: number;
  enabled: boolean;
}

export interface RuleAuditEntry {
  audit_id: string;
  rule_id: string;
  actor: string;
  operation: string;
  before_state: Record<string, unknown> | null;
  after_state: Record<string, unknown> | null;
  timestamp: string;
}

export interface HealthStatus {
  status: string;
  service: string;
  version: string;
  checks: Record<string, string>;
}

export interface MetricsSnapshot {
  requests_total: number;
  errors_total: number;
  decisions: Record<string, number>;
  avg_latency_ms: number;
  max_latency_ms: number;
}

export interface ModelListResponse {
  active_version: string;
  versions: Array<{
    version: string;
    is_active: boolean;
    trained_on: string;
    created_at: string;
    schema_hash: string;
  }>;
}

export interface ModelCard {
  model_version: string;
  created_at: string;
  trained_on: string;
  schema_hash: string;
  feature_count: number;
  fusion_config: Record<string, number | string>;
  checksums_sha256: Record<string, string>;
  evaluations: Record<string, Record<string, Record<string, unknown>>>;
}

export type AlertSeverity = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type AlertStatus = "OPEN" | "ACKNOWLEDGED" | "RESOLVED";

export interface FraudAlert {
  alert_id: string;
  event_id: string;
  transaction_id: string;
  alert_type: string;
  account_id: string;
  device_id: string;
  ip_address: string;
  severity: AlertSeverity;
  risk_score: number;
  decision: Decision;
  reason: string;
  metadata: Record<string, unknown>;
  occurrence_count?: number;
  first_seen_at?: string | null;
  last_seen_at?: string | null;
  status: AlertStatus;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface PaginatedAlerts {
  items: FraudAlert[];
  total: number;
  limit: number;
  offset: number;
}

export interface FeatureContribution {
  feature: string;
  value: number;
  shap_value: number;
  direction: "INCREASES_RISK" | "DECREASES_RISK";
}

export interface AnomalyDriver {
  feature: string;
  value: number;
  deviation_z: number;
}

export interface TransactionExplanation {
  transaction_id: string;
  decision: Decision;
  final_risk_score: number;
  base_value: number;
  explainer_type: "tree_shap" | "heuristic_fallback";
  top_features: FeatureContribution[];
  anomaly_drivers: AnomalyDriver[];
  reason_codes: string[];
  triggered_rules: TriggeredRuleDetail[];
  model_version: string;
  cached: boolean;
  latency_ms: number;
}

export type EntityType = "account" | "device" | "ip" | "merchant" | "payment_method";

export interface GraphNode {
  id: string;
  entity_type: EntityType;
  entity_id: string;
  tx_count: number;
  fraud_count: number;
  hop: number;
}

export interface GraphEdge {
  src: string;
  dst: string;
  relation_type: string;
  tx_count: number;
  fraud_count: number;
  last_seen_at: string;
}

export interface EntityGraphResponse {
  root_type: EntityType;
  root_id: string;
  risk_score: number;
  ring_detected: boolean;
  connected_fraud_count: number;
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface FraudRingSummary {
  hub_type: EntityType;
  hub_id: string;
  account_count: number;
  tx_count: number;
  fraud_count: number;
  risk_score: number;
  sample_accounts: string[];
  last_seen_at: string;
}

export type CasePriority = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type CaseStatus = "OPEN" | "IN_REVIEW" | "ESCALATED" | "CLOSED";
export type CaseDisposition = "CONFIRMED_FRAUD" | "FALSE_POSITIVE" | "INCONCLUSIVE";

export interface CaseSummary {
  case_id: string;
  title: string;
  account_id: string;
  priority: CasePriority;
  status: CaseStatus;
  assigned_to: string | null;
  disposition: CaseDisposition | null;
  summary: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  closed_by: string | null;
  closed_at: string | null;
}

export interface CaseDetail extends CaseSummary {
  links: Array<{ id: number; alert_id: string | null; transaction_id: string | null; added_by: string; added_at: string }>;
  notes: Array<{ note_id: string; author: string; body: string; created_at: string }>;
  audit_log: Array<{ audit_id: string; actor: string; action: string; details: Record<string, unknown>; created_at: string }>;
}

export interface CaseMetrics {
  total: number;
  by_status: Record<string, number>;
  by_disposition: Record<string, number>;
}

export interface FeatureDriftItem {
  psi: number;
  status: "STABLE" | "WARNING" | "CRITICAL";
}

export interface ModelDriftReport {
  overall_status: "STABLE" | "WARNING" | "CRITICAL" | "NO_DATA";
  max_psi: number;
  n_samples: number;
  features: Record<string, FeatureDriftItem>;
}

export interface ModelCompareResult {
  champion: string;
  challenger: string;
  promote: boolean;
  pr_auc_delta: number;
  roc_auc_delta: number;
  block_fpr_delta: number;
  reasons: string[];
}
