import { useCallback, useEffect, useRef, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, CheckCircle2, Radio, RefreshCw } from "lucide-react";
import { apiClient } from "../services/apiClient";
import type {
  AlertSeverity,
  FraudAlert,
  MetricsSnapshot,
  TransactionSummary,
} from "../types/fraud";

interface LiveMonitorProps {
  apiKey: string;
  role?: "admin" | "analyst" | "viewer";
  onOpenCases?: () => void;
}

const SEVERITY_BADGE: Record<AlertSeverity, string> = {
  LOW: "bg-slate-700/60 text-slate-200 border-slate-600",
  MEDIUM: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  HIGH: "bg-orange-500/15 text-orange-300 border-orange-500/40",
  CRITICAL: "bg-rose-500/15 text-rose-300 border-rose-500/40",
};

export function LiveMonitor({ apiKey, role = "viewer", onOpenCases }: LiveMonitorProps) {
  const [metrics, setMetrics] = useState<MetricsSnapshot | null>(null);
  const [txns, setTxns] = useState<TransactionSummary[]>([]);
  const [alerts, setAlerts] = useState<FraudAlert[]>([]);
  const [severityFilter, setSeverityFilter] = useState<string>("ALL");
  const [statusFilter, setStatusFilter] = useState<string>("ALL");
  const [streamState, setStreamState] = useState<"connecting" | "streaming" | "reconnecting">("connecting");
  const [error, setError] = useState<string | null>(null);
  const lastEventIdRef = useRef<string | null>(null);

  const canActOnAlerts = role === "analyst" || role === "admin";

  const loadSnapshot = useCallback(async () => {
    try {
      const [m, t, a] = await Promise.all([
        apiClient.getMetrics(apiKey),
        apiClient.listTransactions(30, 0, apiKey),
        apiClient.listAlerts(apiKey),
      ]);
      setMetrics(m);
      setTxns(t.items);
      setAlerts(a.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load live metrics");
    }
  }, [apiKey]);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  // Secure fetch()-based SSE client using Authorization: Bearer <jwt> + Last-Event-ID replay
  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    let retryMs = 1000;

    const connect = async () => {
      while (active && !controller.signal.aborted) {
        try {
          setStreamState(lastEventIdRef.current ? "reconnecting" : "connecting");
          const headers: Record<string, string> = {
            Authorization: `Bearer ${apiKey}`,
          };
          if (lastEventIdRef.current) {
            headers["Last-Event-ID"] = lastEventIdRef.current;
          }

          const resp = await fetch("/api/v1/stream/events", {
            headers,
            signal: controller.signal,
          });
          if (!resp.ok || !resp.body) {
            throw new Error(`SSE HTTP ${resp.status}`);
          }

          setStreamState("streaming");
          retryMs = 1000;
          const reader = resp.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";

          while (active) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });

            let boundary = buffer.indexOf("\n\n");
            while (boundary !== -1) {
              const rawFrame = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              boundary = buffer.indexOf("\n\n");

              if (!rawFrame.trim() || rawFrame.startsWith(":")) continue;

              let evtId: string | null = null;
              let evtType = "message";
              let evtData = "";
              for (const line of rawFrame.split("\n")) {
                if (line.startsWith("id:")) evtId = line.slice(3).trim();
                else if (line.startsWith("event:")) evtType = line.slice(6).trim();
                else if (line.startsWith("data:")) evtData += line.slice(5).trim();
              }

              if (evtId) lastEventIdRef.current = evtId;
              if (!evtData) continue;

              try {
                const parsed = JSON.parse(evtData) as Record<string, unknown>;
                if (evtType === "transaction_scored") {
                  const summary = parsed as unknown as TransactionSummary;
                  setTxns((prev) => {
                    if (prev.some((x) => x.transaction_id === summary.transaction_id)) return prev;
                    return [summary, ...prev].slice(0, 30);
                  });
                  void apiClient.getMetrics(apiKey).then(setMetrics).catch(() => {});
                } else if (
                  evtType === "alert_created" ||
                  evtType === "alert_acknowledged" ||
                  evtType === "alert_resolved"
                ) {
                  const alertObj = parsed as unknown as FraudAlert;
                  setAlerts((prev) => {
                    const rest = prev.filter((a) => a.alert_id !== alertObj.alert_id);
                    return [alertObj, ...rest].slice(0, 50);
                  });
                }
              } catch {
                // ignore malformed frame
              }
            }
          }
        } catch {
          if (!active || controller.signal.aborted) break;
          setStreamState("reconnecting");
          const jitter = Math.floor(Math.random() * 500);
          await new Promise((r) => setTimeout(r, retryMs + jitter));
          retryMs = Math.min(10_000, retryMs * 2);
        }
      }
    };

    void connect();
    return () => {
      active = false;
      controller.abort();
    };
  }, [apiKey]);

  const handleAck = async (alertId: string) => {
    try {
      const updated = await apiClient.acknowledgeAlert(alertId, apiKey);
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to acknowledge alert");
    }
  };

  const handleResolve = async (alertId: string) => {
    try {
      const updated = await apiClient.resolveAlert(alertId, apiKey);
      setAlerts((prev) => prev.map((a) => (a.alert_id === updated.alert_id ? updated : a)));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve alert");
    }
  };

  const handleCreateCase = async (alert: FraudAlert) => {
    try {
      await apiClient.createCase(
        {
          title: `${alert.alert_type} (${alert.account_id})`,
          account_id: alert.account_id,
          priority: alert.severity === "CRITICAL" ? "CRITICAL" : alert.severity === "HIGH" ? "HIGH" : "MEDIUM",
          alert_ids: [alert.alert_id],
          transaction_ids: alert.transaction_id ? [alert.transaction_id] : [],
        },
        apiKey,
      );
      setError(null);
      onOpenCases?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create case from alert");
    }
  };

  const total = metrics?.requests_total ?? 0;
  const approveCount = metrics?.decisions.APPROVE ?? 0;
  const reviewCount = metrics?.decisions.REVIEW ?? 0;
  const blockCount = metrics?.decisions.BLOCK ?? 0;
  const pct = (n: number) => (total > 0 ? `${((n / total) * 100).toFixed(1)}%` : "0.0%");

  const chartData = [...txns]
    .reverse()
    .map((t, idx) => ({
      idx: idx + 1,
      risk: Number((t.final_risk_score * 100).toFixed(1)),
      supervised: Number((t.supervised_score * 100).toFixed(1)),
      anomaly: Number((t.anomaly_score * 100).toFixed(1)),
    }));

  const filteredAlerts = alerts.filter((a) => {
    const matchSev = severityFilter === "ALL" || a.severity === severityFilter;
    const matchSt = statusFilter === "ALL" || a.status === statusFilter;
    return matchSev && matchSt;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Live Intelligence Monitor</h2>
          <p className="text-sm text-slate-400">
            Real-time SSE transaction stream, fraud alerts, and hybrid risk telemetry
          </p>
        </div>
        <div className="flex items-center gap-3">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium border ${
              streamState === "streaming"
                ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
                : "bg-amber-500/15 text-amber-300 border-amber-500/30"
            }`}
          >
            <Radio className="w-3.5 h-3.5" />
            {streamState === "streaming" ? "SSE Live" : streamState}
          </span>
          <button
            type="button"
            onClick={() => void loadSnapshot()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-white"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4">
        <KpiCard label="Total Scored" value={String(total)} sub="Session requests" />
        <KpiCard label="Approve Rate" value={pct(approveCount)} sub={`${approveCount} approved`} accent="text-emerald-400" />
        <KpiCard label="Review Rate" value={pct(reviewCount)} sub={`${reviewCount} flagged`} accent="text-amber-400" />
        <KpiCard label="Block Rate" value={pct(blockCount)} sub={`${blockCount} blocked`} accent="text-rose-400" />
        <KpiCard
          label="Avg Latency"
          value={`${metrics?.avg_latency_ms ?? 0} ms`}
          sub={`Max ${metrics?.max_latency_ms ?? 0} ms`}
        />
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <h3 className="text-sm font-semibold text-white mb-4">Recent Risk Score Stream (%)</h3>
        {chartData.length === 0 ? (
          <p className="text-sm text-slate-500 py-10 text-center">
            No transactions scored yet. Use Transaction Tester or run the stream producer.
          </p>
        ) : (
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="idx" stroke="#94a3b8" fontSize={12} />
                <YAxis domain={[0, 100]} stroke="#94a3b8" fontSize={12} unit="%" />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }} />
                <Area type="monotone" dataKey="risk" name="Hybrid Risk %" stroke="#10b981" fill="#10b981" fillOpacity={0.2} />
                <Area type="monotone" dataKey="supervised" name="Supervised %" stroke="#38bdf8" fillOpacity={0} />
                <Area type="monotone" dataKey="anomaly" name="Anomaly %" stroke="#a855f7" fillOpacity={0} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-400" />
            <h3 className="text-sm font-semibold text-white">
              Real-Time Fraud Alerts ({filteredAlerts.length})
            </h3>
          </div>
          <div className="flex gap-2 text-xs">
            <select
              aria-label="Filter by severity"
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200"
            >
              <option value="ALL">All Severities</option>
              <option value="CRITICAL">CRITICAL</option>
              <option value="HIGH">HIGH</option>
              <option value="MEDIUM">MEDIUM</option>
              <option value="LOW">LOW</option>
            </select>
            <select
              aria-label="Filter by status"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="bg-slate-950 border border-slate-700 rounded-lg px-2.5 py-1.5 text-slate-200"
            >
              <option value="ALL">All Statuses</option>
              <option value="OPEN">OPEN</option>
              <option value="ACKNOWLEDGED">ACKNOWLEDGED</option>
              <option value="RESOLVED">RESOLVED</option>
            </select>
          </div>
        </div>

        {filteredAlerts.length === 0 ? (
          <p className="text-xs text-slate-500 py-6 text-center">No alerts match the current filter.</p>
        ) : (
          <div className="space-y-2">
            {filteredAlerts.slice(0, 20).map((a) => (
              <div
                key={a.alert_id}
                className="flex flex-wrap items-center justify-between gap-3 bg-slate-950/70 border border-slate-800 rounded-lg px-4 py-3 text-xs"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded-full font-semibold border ${SEVERITY_BADGE[a.severity]}`}>
                      {a.severity}
                    </span>
                    <span className="font-mono text-amber-300">{a.alert_type}</span>
                    {a.occurrence_count && a.occurrence_count > 1 && (
                      <span className="px-1.5 py-0.5 rounded bg-slate-800 text-amber-200 font-mono text-[10px]">
                        x{a.occurrence_count}
                      </span>
                    )}
                    <span className="text-slate-400">Account: {a.account_id}</span>
                  </div>
                  <p className="text-slate-300">{a.reason}</p>
                </div>

                <div className="flex items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 font-mono">
                    {a.status}
                  </span>
                  {canActOnAlerts && a.status === "OPEN" && (
                    <button
                      type="button"
                      onClick={() => void handleAck(a.alert_id)}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-amber-600/80 hover:bg-amber-500 text-white font-medium"
                    >
                      <CheckCircle2 className="w-3.5 h-3.5" />
                      Acknowledge
                    </button>
                  )}
                  {canActOnAlerts && (a.status === "OPEN" || a.status === "ACKNOWLEDGED") && (
                    <button
                      type="button"
                      onClick={() => void handleResolve(a.alert_id)}
                      className="px-2.5 py-1 rounded bg-emerald-600/80 hover:bg-emerald-500 text-white font-medium"
                    >
                      Resolve
                    </button>
                  )}
                  {canActOnAlerts && (
                    <button
                      type="button"
                      onClick={() => void handleCreateCase(a)}
                      className="px-2.5 py-1 rounded bg-sky-600/80 hover:bg-sky-500 text-white font-medium"
                    >
                      Create Case
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function KpiCard({
  label,
  value,
  sub,
  accent = "text-white",
}: {
  label: string;
  value: string;
  sub: string;
  accent?: string;
}) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <p className="text-xs text-slate-400">{label}</p>
      <p className={`text-2xl font-bold mt-1 ${accent}`}>{value}</p>
      <p className="text-xs text-slate-500 mt-1">{sub}</p>
    </div>
  );
}
