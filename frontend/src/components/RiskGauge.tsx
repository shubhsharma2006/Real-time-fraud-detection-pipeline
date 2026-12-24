import type { Decision } from "../types/fraud";

interface RiskGaugeProps {
  score: number;
  decision: Decision;
  latencyMs?: number;
}

const DECISION_STYLES: Record<Decision, string> = {
  APPROVE: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  REVIEW: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  BLOCK: "bg-rose-500/15 text-rose-300 border-rose-500/40",
};

const BAR_COLORS: Record<Decision, string> = {
  APPROVE: "bg-emerald-500",
  REVIEW: "bg-amber-500",
  BLOCK: "bg-rose-500",
};

export function RiskGauge({ score, decision, latencyMs }: RiskGaugeProps) {
  const pct = Math.round(Math.min(1, Math.max(0, score)) * 100);

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
      <div className="flex items-center justify-between mb-3">
        <div>
          <p className="text-xs uppercase tracking-wider text-slate-400">Hybrid Risk Score</p>
          <p className="text-3xl font-bold text-white mt-0.5">{(score * 100).toFixed(1)}%</p>
        </div>
        <span
          className={`px-3 py-1 rounded-full text-xs font-semibold border ${DECISION_STYLES[decision]}`}
        >
          {decision}
        </span>
      </div>

      <div className="w-full h-3 rounded-full bg-slate-800 overflow-hidden">
        <div
          className={`h-full transition-all duration-300 ${BAR_COLORS[decision]}`}
          style={{ width: `${pct}%` }}
        />
      </div>

      <div className="flex justify-between text-[11px] text-slate-500 mt-2">
        <span>0% Approve</span>
        <span>30% Review</span>
        <span>70%+ Block</span>
        {latencyMs !== undefined && <span className="text-slate-400">{latencyMs} ms</span>}
      </div>
    </div>
  );
}
