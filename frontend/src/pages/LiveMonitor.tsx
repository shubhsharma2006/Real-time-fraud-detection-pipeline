import { useCallback, useEffect, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { RefreshCw } from "lucide-react";
import { apiClient } from "../services/apiClient";
import type { MetricsSnapshot, TransactionSummary } from "../types/fraud";

interface LiveMonitorProps {
  apiKey: string;
}

export function LiveMonitor({ apiKey }: LiveMonitorProps) {
  const [metrics, setMetrics] = useState<MetricsSnapshot | null>(null);
  const [txns, setTxns] = useState<TransactionSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [autoRefresh, setAutoRefresh] = useState(true);

  const load = useCallback(async () => {
    try {
      const [m, t] = await Promise.all([
        apiClient.getMetrics(),
        apiClient.listTransactions(30, 0, apiKey),
      ]);
      setMetrics(m);
      setTxns(t.items);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load live metrics");
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
    if (!autoRefresh) return;
    const id = window.setInterval(() => void load(), 3000);
    return () => window.clearInterval(id);
  }, [load, autoRefresh]);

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

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Live Monitor</h2>
          <p className="text-sm text-slate-400">
            Real-time hybrid scoring throughput, decision distribution, and latency
          </p>
        </div>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="accent-emerald-500"
            />
            Auto-refresh (3s)
          </label>
          <button
            type="button"
            onClick={() => void load()}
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
          <p className="text-sm text-slate-500 py-12 text-center">
            No transactions scored yet. Use Transaction Tester or run the stream producer.
          </p>
        ) : (
          <div className="h-64 w-full">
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
