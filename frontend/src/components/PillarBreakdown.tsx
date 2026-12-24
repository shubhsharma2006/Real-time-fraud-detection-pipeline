import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PillarBreakdown as PillarBreakdownType } from "../types/fraud";

interface PillarBreakdownProps {
  pillars: PillarBreakdownType;
}

export function PillarBreakdown({ pillars }: PillarBreakdownProps) {
  const data = [
    {
      name: "Supervised ML",
      score: Number((pillars.supervised_score * 100).toFixed(1)),
      weight: `${Math.round((pillars.weights.supervised ?? 0.55) * 100)}%`,
      color: "#38bdf8",
    },
    {
      name: "Anomaly (IF)",
      score: Number((pillars.anomaly_score * 100).toFixed(1)),
      weight: `${Math.round((pillars.weights.anomaly ?? 0.25) * 100)}%`,
      color: "#a855f7",
    },
    {
      name: "Rule Engine",
      score: Number((pillars.rule_score * 100).toFixed(1)),
      weight: `${Math.round((pillars.weights.rule ?? 0.2) * 100)}%`,
      color: "#f59e0b",
    },
  ];

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-white">Three-Pillar Engine Breakdown</h3>
        {pillars.override_applied && (
          <span className="text-xs px-2.5 py-0.5 rounded bg-rose-500/20 text-rose-300 border border-rose-500/30">
            Override: {pillars.override_applied}
          </span>
        )}
      </div>

      <div className="h-44 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" margin={{ left: 16, right: 24 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis type="number" domain={[0, 100]} stroke="#94a3b8" fontSize={12} unit="%" />
            <YAxis type="category" dataKey="name" stroke="#cbd5e1" fontSize={12} width={105} />
            <Tooltip
              contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }}
              formatter={(val: number) => [`${val}%`, "Engine Score"]}
            />
            <Bar dataKey="score" radius={[0, 6, 6, 0]}>
              {data.map((entry) => (
                <Cell key={entry.name} fill={entry.color} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div>
        <p className="text-xs font-medium text-slate-400 mb-2">
          Triggered Rules ({pillars.triggered_rules.length})
        </p>
        {pillars.triggered_rules.length === 0 ? (
          <p className="text-xs text-slate-500">No deterministic rules triggered.</p>
        ) : (
          <ul className="space-y-1.5">
            {pillars.triggered_rules.map((r) => (
              <li
                key={r.rule_id}
                className="text-xs flex items-center justify-between bg-slate-950/70 border border-slate-800 rounded-lg px-3 py-2"
              >
                <div>
                  <span className="font-mono text-amber-300">{r.rule_id}</span>
                  <span className="text-slate-300 ml-2">{r.reason}</span>
                </div>
                <span className="text-slate-400 font-mono">+{Math.round(r.risk_contribution * 100)}%</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
