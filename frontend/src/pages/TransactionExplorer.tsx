import { useCallback, useEffect, useState } from "react";
import { ShapWaterfall } from "../components/ShapWaterfall";
import { apiClient } from "../services/apiClient";
import type { Decision, TransactionExplanation, TransactionSummary } from "../types/fraud";

interface TransactionExplorerProps {
  apiKey: string;
}

const BADGE: Record<Decision, string> = {
  APPROVE: "bg-emerald-500/15 text-emerald-300",
  REVIEW: "bg-amber-500/15 text-amber-300",
  BLOCK: "bg-rose-500/15 text-rose-300",
};

export function TransactionExplorer({ apiKey }: TransactionExplorerProps) {
  const [items, setItems] = useState<TransactionSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [query, setQuery] = useState("");
  const [decisionFilter, setDecisionFilter] = useState<string>("ALL");
  const [selectedExp, setSelectedExp] = useState<TransactionExplanation | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleInspectExplain = async (txnId: string) => {
    try {
      const exp = await apiClient.explainTransaction(txnId, apiKey);
      setSelectedExp(exp);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load SHAP explanation");
    }
  };

  const load = useCallback(async () => {
    try {
      const resp = await apiClient.listTransactions(100, 0, apiKey);
      setItems(resp.items);
      setTotal(resp.total);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load transactions");
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = items.filter((t) => {
    const matchesDecision = decisionFilter === "ALL" || t.decision === decisionFilter;
    const q = query.trim().toLowerCase();
    const matchesQuery =
      !q ||
      t.transaction_id.toLowerCase().includes(q) ||
      t.account_id.toLowerCase().includes(q);
    return matchesDecision && matchesQuery;
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Transaction Explorer</h2>
          <p className="text-sm text-slate-400">
            Search and inspect persisted hybrid predictions ({total} total records)
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-white"
        >
          Reload
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="flex flex-wrap gap-3">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search by transaction ID or account ID..."
          className="flex-1 min-w-[240px] bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
        />
        <select
          value={decisionFilter}
          onChange={(e) => setDecisionFilter(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
        >
          <option value="ALL">All Decisions</option>
          <option value="APPROVE">APPROVE</option>
          <option value="REVIEW">REVIEW</option>
          <option value="BLOCK">BLOCK</option>
        </select>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900/60 overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-900 uppercase text-slate-400 border-b border-slate-800">
            <tr>
              <th className="px-4 py-3">Transaction ID</th>
              <th className="px-4 py-3">Account</th>
              <th className="px-4 py-3">Amount (USD)</th>
              <th className="px-4 py-3">Hybrid</th>
              <th className="px-4 py-3">Supervised</th>
              <th className="px-4 py-3">Anomaly</th>
              <th className="px-4 py-3">Rule</th>
              <th className="px-4 py-3">Decision</th>
              <th className="px-4 py-3">Model</th>
              <th className="px-4 py-3">XAI</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/80">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={9} className="px-4 py-10 text-center text-slate-500">
                  No matching transactions found.
                </td>
              </tr>
            ) : (
              filtered.map((t) => (
                <tr key={t.transaction_id} className="hover:bg-slate-800/30">
                  <td className="px-4 py-3 font-mono text-slate-300">{t.transaction_id.slice(0, 12)}...</td>
                  <td className="px-4 py-3 text-slate-200">{t.account_id}</td>
                  <td className="px-4 py-3 font-mono">
                    ${t.amount_usd.toFixed(2)} <span className="text-slate-500">({t.currency})</span>
                  </td>
                  <td className="px-4 py-3 font-mono font-semibold text-white">
                    {(t.final_risk_score * 100).toFixed(1)}%
                  </td>
                  <td className="px-4 py-3 font-mono text-sky-300">
                    {(t.supervised_score * 100).toFixed(1)}%
                  </td>
                  <td className="px-4 py-3 font-mono text-purple-300">
                    {(t.anomaly_score * 100).toFixed(1)}%
                  </td>
                  <td className="px-4 py-3 font-mono text-amber-300">
                    {(t.rule_score * 100).toFixed(1)}%
                  </td>
                  <td className="px-4 py-3">
                    <span className={`px-2 py-0.5 rounded-full font-semibold ${BADGE[t.decision]}`}>
                      {t.decision}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-400">{t.model_version}</td>
                  <td className="px-4 py-3">
                    <button
                      type="button"
                      onClick={() => void handleInspectExplain(t.transaction_id)}
                      className="px-2 py-1 rounded bg-slate-800 hover:bg-slate-700 text-emerald-300 font-medium"
                    >
                      Explain
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {selectedExp && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>
              Explanation for <span className="font-mono text-slate-200">{selectedExp.transaction_id}</span>
            </span>
            <button
              type="button"
              onClick={() => setSelectedExp(null)}
              className="text-slate-400 hover:text-white"
            >
              Close
            </button>
          </div>
          <ShapWaterfall explanation={selectedExp} />
        </div>
      )}
    </div>
  );
}
