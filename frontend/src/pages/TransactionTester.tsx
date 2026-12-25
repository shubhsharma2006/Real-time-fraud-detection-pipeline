import { useState } from "react";
import { Play, Sparkles } from "lucide-react";
import { PillarBreakdown } from "../components/PillarBreakdown";
import { RiskGauge } from "../components/RiskGauge";
import { ShapWaterfall } from "../components/ShapWaterfall";
import { apiClient } from "../services/apiClient";
import type {
  HybridDetectionResponse,
  TransactionExplanation,
  TransactionRequestPayload,
} from "../types/fraud";

interface TransactionTesterProps {
  apiKey: string;
}

function basePayload(): TransactionRequestPayload {
  const pca: Record<string, number> = {};
  for (let i = 1; i <= 28; i += 1) {
    pca[`V${i}`] = 0;
  }
  return {
    Time: 43_200,
    Amount: 85.0,
    currency: "USD",
    account_id: "acct_demo_01",
    device_id: "dev_demo_01",
    payment_method: "card",
    merchant_id: "merch_retail_01",
    ip_address: "192.168.1.10",
    customer_tier: "standard",
    ...pca,
  };
}

const PRESETS: Record<string, () => TransactionRequestPayload> = {
  normal: () => basePayload(),
  knownFraud: () => ({
    ...basePayload(),
    Amount: 650.0,
    V1: -2.4,
    V2: 2.1,
    V4: 2.8,
    V11: 2.2,
    V14: -3.1,
    V17: -2.6,
  }),
  zeroDayAnomaly: () => ({
    ...basePayload(),
    Amount: 3200.0,
    V7: 4.5,
    V10: -4.2,
    V20: 3.6,
  }),
  oddHourRule: () => ({
    ...basePayload(),
    Time: 7200, // 02:00
    Amount: 6200.0,
    currency: "EUR",
  }),
};

export function TransactionTester({ apiKey }: TransactionTesterProps) {
  const [form, setForm] = useState<TransactionRequestPayload>(PRESETS.normal);
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [result, setResult] = useState<HybridDetectionResponse | null>(null);
  const [explanation, setExplanation] = useState<TransactionExplanation | null>(null);
  const [explaining, setExplaining] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError(null);
    setExplanation(null);
    try {
      const payload: TransactionRequestPayload = {
        ...form,
        ...(idempotencyKey.trim() ? { idempotency_key: idempotencyKey.trim() } : {}),
      };
      const resp = await apiClient.detectTransaction(payload, apiKey);
      setResult(resp);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Prediction request failed");
    } finally {
      setLoading(false);
    }
  };

  const handleExplain = async () => {
    setExplaining(true);
    setError(null);
    try {
      const exp = await apiClient.explainPayload(form, apiKey);
      setExplanation(exp);
    } catch (err) {
      setError(err instanceof Error ? err.message : "SHAP explanation failed");
    } finally {
      setExplaining(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Transaction Tester</h2>
        <p className="text-sm text-slate-400">
          Submit real transactions or scenario presets to inspect all three detection engines
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setForm(PRESETS.normal())}
          className="px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200"
        >
          Preset: Normal Purchase
        </button>
        <button
          type="button"
          onClick={() => setForm(PRESETS.knownFraud())}
          className="px-3 py-1.5 rounded-lg text-xs font-medium bg-sky-500/15 hover:bg-sky-500/25 text-sky-300 border border-sky-500/30"
        >
          Preset: Known Fraud Pattern
        </button>
        <button
          type="button"
          onClick={() => setForm(PRESETS.zeroDayAnomaly())}
          className="px-3 py-1.5 rounded-lg text-xs font-medium bg-purple-500/15 hover:bg-purple-500/25 text-purple-300 border border-purple-500/30"
        >
          Preset: Zero-Day Anomaly
        </button>
        <button
          type="button"
          onClick={() => setForm(PRESETS.oddHourRule())}
          className="px-3 py-1.5 rounded-lg text-xs font-medium bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/30"
        >
          Preset: Odd-Hour High EUR
        </button>
      </div>

      <div className="grid lg:grid-cols-2 gap-6">
        <form
          onSubmit={handleSubmit}
          className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4"
        >
          <div className="grid grid-cols-2 gap-4">
            <Field label="Amount">
              <input
                type="number"
                step="0.01"
                value={form.Amount}
                onChange={(e) => setForm({ ...form, Amount: Number(e.target.value) })}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
              />
            </Field>
            <Field label="Currency">
              <select
                value={form.currency}
                onChange={(e) => setForm({ ...form, currency: e.target.value })}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
              >
                {["USD", "EUR", "GBP", "INR", "CAD", "AUD"].map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Account ID">
              <input
                type="text"
                value={form.account_id}
                onChange={(e) => setForm({ ...form, account_id: e.target.value })}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
              />
            </Field>
            <Field label="Device ID">
              <input
                type="text"
                value={form.device_id}
                onChange={(e) => setForm({ ...form, device_id: e.target.value })}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
              />
            </Field>
            <Field label="Time (sec)">
              <input
                type="number"
                value={form.Time}
                onChange={(e) => setForm({ ...form, Time: Number(e.target.value) })}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
              />
            </Field>
            <Field label="Idempotency Key (optional)">
              <input
                type="text"
                placeholder="e.g. txn-idem-123"
                value={idempotencyKey}
                onChange={(e) => setIdempotencyKey(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm text-white"
              />
            </Field>
          </div>

          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm font-semibold text-white transition-colors"
          >
            <Play className="w-4 h-4" />
            {loading ? "Evaluating..." : "Run Hybrid Detection"}
          </button>
        </form>

        <div className="space-y-4">
          {result ? (
            <>
              <RiskGauge
                score={result.final_risk_score}
                decision={result.decision}
                latencyMs={result.latency_ms}
              />
              <PillarBreakdown pillars={result.pillars} />
              <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs text-slate-400 flex flex-wrap justify-between gap-2">
                <span>
                  ID: <span className="font-mono text-slate-200">{result.transaction_id}</span>
                </span>
                <span>
                  Normalized: <span className="text-slate-200">${result.amount_usd} USD</span>
                </span>
                {result.idempotent_replay && (
                  <span className="px-2 py-0.5 rounded bg-sky-500/20 text-sky-300">
                    Idempotent Replay
                  </span>
                )}
              </div>
              <button
                type="button"
                disabled={explaining}
                onClick={() => void handleExplain()}
                className="w-full inline-flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-emerald-300"
              >
                <Sparkles className="w-4 h-4" />
                {explaining ? "Computing SHAP Attributions..." : "Explain Prediction (SHAP)"}
              </button>
              {explanation && <ShapWaterfall explanation={explanation} />}
            </>
          ) : (
            <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-12 text-center text-sm text-slate-500">
              Submit a transaction to view the hybrid risk score and 3-pillar breakdown.
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="block text-xs text-slate-400 mb-1">{label}</span>
      {children}
    </label>
  );
}
