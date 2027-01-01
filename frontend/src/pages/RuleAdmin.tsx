import { useCallback, useEffect, useState } from "react";
import { Plus } from "lucide-react";
import { apiClient } from "../services/apiClient";
import type { FraudRule, RuleAuditEntry, RuleCreatePayload } from "../types/fraud";

interface RuleAdminProps {
  apiKey: string;
  role: "admin" | "analyst" | "viewer";
}

export function RuleAdmin({ apiKey, role }: RuleAdminProps) {
  const isAdmin = role === "admin";
  const [rules, setRules] = useState<FraudRule[]>([]);
  const [audit, setAudit] = useState<RuleAuditEntry[]>([]);
  const [backtest, setBacktest] = useState<{
    total_evaluated: number;
    matched_count: number;
    match_rate: number;
    matched_amount_usd: number;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [newRule, setNewRule] = useState<RuleCreatePayload>({
    rule_id: "RULE_CUSTOM_HIGH_AMT",
    name: "Custom High Amount",
    description: "Flags transactions above $3,500 USD equivalent",
    condition_type: "AMOUNT_USD_GT",
    threshold: 3500,
    risk_weight: 0.3,
    action: "SCORE_BOOST",
    allow_override: false,
    priority: 40,
    enabled: true,
  });

  const load = useCallback(async () => {
    try {
      const [r, a] = await Promise.all([
        apiClient.listRules(apiKey),
        apiClient.listRuleAudit(apiKey),
      ]);
      setRules(r);
      setAudit(a);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load rules");
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleToggle = async (rule: FraudRule) => {
    try {
      await apiClient.updateRule(rule.rule_id, { enabled: !rule.enabled }, apiKey);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update rule");
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiClient.createRule(newRule, apiKey);
      setError(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create rule");
    }
  };

  const handleBacktest = async () => {
    try {
      const res = await apiClient.simulateRule(newRule, apiKey);
      setBacktest(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to backtest rule");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Rule Administration</h2>
        <p className="text-sm text-slate-400">
          Manage currency-aware fraud rules, priorities, overrides, and immutable audit history
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/60 overflow-hidden">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-900 text-xs uppercase text-slate-400 border-b border-slate-800">
            <tr>
              <th className="px-4 py-3">Priority</th>
              <th className="px-4 py-3">Rule ID</th>
              <th className="px-4 py-3">Condition</th>
              <th className="px-4 py-3">Action</th>
              <th className="px-4 py-3">Weight</th>
              <th className="px-4 py-3">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/80">
            {rules.map((r) => (
              <tr key={r.rule_id} className="hover:bg-slate-800/30">
                <td className="px-4 py-3 font-mono text-slate-300">{r.priority}</td>
                <td className="px-4 py-3">
                  <div className="font-mono text-xs text-emerald-300">{r.rule_id}</div>
                  <div className="text-xs text-slate-400">{r.name}</div>
                </td>
                <td className="px-4 py-3 text-xs text-slate-300">
                  {r.condition_type} ({r.threshold})
                </td>
                <td className="px-4 py-3 text-xs font-mono text-amber-300">{r.action}</td>
                <td className="px-4 py-3 font-mono text-xs">{r.risk_weight}</td>
                <td className="px-4 py-3">
                  {isAdmin ? (
                    <button
                      type="button"
                      onClick={() => void handleToggle(r)}
                      className={`px-2.5 py-1 rounded-full text-xs font-medium ${
                        r.enabled
                          ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                          : "bg-slate-800 text-slate-400 border border-slate-700"
                      }`}
                    >
                      {r.enabled ? "Enabled" : "Disabled"}
                    </button>
                  ) : (
                    <span
                      className={`px-2.5 py-1 rounded-full text-xs font-medium ${
                        r.enabled
                          ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                          : "bg-slate-800 text-slate-400 border border-slate-700"
                      }`}
                    >
                      {r.enabled ? "Enabled" : "Disabled"}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {isAdmin && (
        <form
          onSubmit={handleCreate}
          className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4"
        >
          <h3 className="text-sm font-semibold text-white">Create New Rule (Admin Role Required)</h3>
          <div className="grid sm:grid-cols-3 gap-4 text-xs">
            <input
              type="text"
              value={newRule.rule_id}
              onChange={(e) => setNewRule({ ...newRule, rule_id: e.target.value.toUpperCase() })}
              placeholder="RULE_ID"
              className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white font-mono"
            />
            <input
              type="text"
              value={newRule.name}
              onChange={(e) => setNewRule({ ...newRule, name: e.target.value })}
              placeholder="Rule Name"
              className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
            <input
              type="number"
              value={newRule.threshold}
              onChange={(e) => setNewRule({ ...newRule, threshold: Number(e.target.value) })}
              placeholder="Threshold (USD)"
              className="bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white"
            >
              <Plus className="w-4 h-4" />
              Add Rule
            </button>
            <button
              type="button"
              onClick={() => void handleBacktest()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white"
            >
              Backtest Rule
            </button>
            {backtest && (
              <span className="text-xs text-sky-300">
                Matched {backtest.matched_count}/{backtest.total_evaluated} txns (
                {(backtest.match_rate * 100).toFixed(1)}%, ${backtest.matched_amount_usd.toLocaleString()})
              </span>
            )}
          </div>
        </form>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
        <h3 className="text-sm font-semibold text-white mb-3">Rule Audit History</h3>
        {audit.length === 0 ? (
          <p className="text-xs text-slate-500">No rule mutations recorded yet.</p>
        ) : (
          <ul className="space-y-2 text-xs">
            {audit.slice(0, 10).map((entry) => (
              <li
                key={entry.audit_id}
                className="flex items-center justify-between bg-slate-950/60 border border-slate-800 rounded-lg px-3 py-2"
              >
                <span>
                  <span className="font-mono text-amber-300">{entry.operation}</span>{" "}
                  <span className="font-mono text-slate-200">{entry.rule_id}</span>{" "}
                  <span className="text-slate-400">by {entry.actor}</span>
                </span>
                <span className="text-slate-500">{new Date(entry.timestamp).toLocaleString()}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
