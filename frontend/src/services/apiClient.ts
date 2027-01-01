import type {
  CaseDetail,
  CaseDisposition,
  CaseMetrics,
  CasePriority,
  CaseSummary,
  EntityGraphResponse,
  EntityType,
  FraudAlert,
  FraudRingSummary,
  FraudRule,
  HealthStatus,
  HybridDetectionResponse,
  MetricsSnapshot,
  ModelCard,
  ModelCompareResult,
  ModelDriftReport,
  ModelListResponse,
  PaginatedAlerts,
  PaginatedTransactions,
  RuleAuditEntry,
  RuleCreatePayload,
  TransactionExplanation,
  TransactionRequestPayload,
} from "../types/fraud";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "";

export interface AuthSession {
  access_token: string;
  username: string;
  role: "admin" | "analyst" | "viewer";
}

let onUnauthorizedHandler: (() => void) | null = null;

export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorizedHandler = fn;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string,
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401 && onUnauthorizedHandler) {
    onUnauthorizedHandler();
  }

  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const errBody = (await res.json()) as { detail?: string; message?: string };
      message = errBody.message ?? errBody.detail ?? message;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(message);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const apiClient = {
  getHealthReady: () => request<HealthStatus>("/health/ready"),
  getMetrics: (token: string) => request<MetricsSnapshot>("/metrics", {}, token),

  login: (username: string, password: string) =>
    request<AuthSession & { expires_in: number }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),

  logout: (token: string) =>
    request<{ status: string }>("/api/v1/auth/logout", { method: "POST" }, token),

  detectTransaction: (payload: TransactionRequestPayload, token: string) =>
    request<HybridDetectionResponse>(
      "/api/v1/detect",
      { method: "POST", body: JSON.stringify(payload) },
      token,
    ),

  listTransactions: (limit = 50, offset = 0, token: string) =>
    request<PaginatedTransactions>(
      `/api/v1/transactions?limit=${limit}&offset=${offset}`,
      {},
      token,
    ),

  listRules: (token: string) => request<FraudRule[]>("/api/v1/rules", {}, token),

  createRule: (payload: RuleCreatePayload, token: string) =>
    request<FraudRule>(
      "/api/v1/rules",
      { method: "POST", body: JSON.stringify(payload) },
      token,
    ),

  updateRule: (ruleId: string, patch: Partial<FraudRule>, token: string) =>
    request<FraudRule>(
      `/api/v1/rules/${encodeURIComponent(ruleId)}`,
      { method: "PATCH", body: JSON.stringify(patch) },
      token,
    ),

  listRuleAudit: (token: string) => request<RuleAuditEntry[]>("/api/v1/rules/audit", {}, token),

  listModels: (token: string) => request<ModelListResponse>("/api/v1/models", {}, token),
  getActiveModelCard: (token: string) => request<ModelCard>("/api/v1/models/active", {}, token),
  activateModel: (version: string, token: string) =>
    request<{ status: string; active_version: string }>(
      `/api/v1/models/${encodeURIComponent(version)}/activate`,
      { method: "POST" },
      token,
    ),

  listAlerts: (token: string, severity?: string, statusFilter?: string) => {
    const params = new URLSearchParams({ limit: "50", offset: "0" });
    if (severity && severity !== "ALL") params.set("severity", severity);
    if (statusFilter && statusFilter !== "ALL") params.set("status", statusFilter);
    return request<PaginatedAlerts>(`/api/v1/alerts?${params.toString()}`, {}, token);
  },

  acknowledgeAlert: (alertId: string, token: string) =>
    request<FraudAlert>(
      `/api/v1/alerts/${encodeURIComponent(alertId)}/ack`,
      { method: "POST" },
      token,
    ),

  resolveAlert: (alertId: string, token: string) =>
    request<FraudAlert>(
      `/api/v1/alerts/${encodeURIComponent(alertId)}/resolve`,
      { method: "POST" },
      token,
    ),

  explainTransaction: (transactionId: string, token: string) =>
    request<TransactionExplanation>(
      `/api/v1/transactions/${encodeURIComponent(transactionId)}/explain`,
      {},
      token,
    ),

  explainPayload: (payload: TransactionRequestPayload, token: string) =>
    request<TransactionExplanation>(
      "/api/v1/explain",
      { method: "POST", body: JSON.stringify(payload) },
      token,
    ),

  getEntityGraph: (entityType: EntityType, entityId: string, token: string) =>
    request<EntityGraphResponse>(
      `/api/v1/graph/entity/${encodeURIComponent(entityType)}/${encodeURIComponent(entityId)}`,
      {},
      token,
    ),

  listFraudRings: (limit = 20, token: string) =>
    request<FraudRingSummary[]>(`/api/v1/graph/rings?limit=${limit}`, {}, token),

  listCases: (statusFilter: string | undefined, token: string) => {
    const params = new URLSearchParams({ limit: "50", offset: "0" });
    if (statusFilter) params.set("status", statusFilter);
    return request<{ items: CaseSummary[]; total: number; limit: number; offset: number }>(
      `/api/v1/cases?${params.toString()}`,
      {},
      token,
    );
  },

  getCaseSummary: (token: string) => request<CaseMetrics>("/api/v1/cases/summary", {}, token),

  getCaseDetail: (caseId: string, token: string) =>
    request<CaseDetail>(`/api/v1/cases/${encodeURIComponent(caseId)}`, {}, token),

  createCase: (
    payload: { title: string; account_id: string; priority: CasePriority; alert_ids?: string[]; transaction_ids?: string[] },
    token: string,
  ) => request<CaseDetail>("/api/v1/cases", { method: "POST", body: JSON.stringify(payload) }, token),

  assignCase: (caseId: string, assigned_to: string, token: string) =>
    request<CaseDetail>(
      `/api/v1/cases/${encodeURIComponent(caseId)}/assign`,
      { method: "POST", body: JSON.stringify({ assigned_to }) },
      token,
    ),

  updateCaseStatus: (caseId: string, status: "IN_REVIEW" | "ESCALATED", token: string) =>
    request<CaseDetail>(
      `/api/v1/cases/${encodeURIComponent(caseId)}/status`,
      { method: "POST", body: JSON.stringify({ status }) },
      token,
    ),

  addCaseNote: (caseId: string, body: string, token: string) =>
    request<CaseDetail>(
      `/api/v1/cases/${encodeURIComponent(caseId)}/notes`,
      { method: "POST", body: JSON.stringify({ body }) },
      token,
    ),

  closeCase: (caseId: string, disposition: CaseDisposition, token: string) =>
    request<CaseDetail>(
      `/api/v1/cases/${encodeURIComponent(caseId)}/close`,
      { method: "POST", body: JSON.stringify({ disposition }) },
      token,
    ),

  getModelDrift: (version: string, token: string) =>
    request<ModelDriftReport>(`/api/v1/models/${encodeURIComponent(version)}/drift`, {}, token),

  compareModels: (champion: string, challenger: string, token: string) =>
    request<ModelCompareResult>(
      `/api/v1/models/compare?champion=${encodeURIComponent(champion)}&challenger=${encodeURIComponent(challenger)}`,
      {},
      token,
    ),

  simulateRule: (payload: RuleCreatePayload, token: string) =>
    request<{
      rule_id: string;
      total_evaluated: number;
      matched_count: number;
      match_rate: number;
      matched_amount_usd: number;
    }>("/api/v1/rules/simulate", { method: "POST", body: JSON.stringify(payload) }, token),
};
