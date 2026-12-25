import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { TransactionExplanation } from "../types/fraud";

interface ShapWaterfallProps {
  explanation: TransactionExplanation;
}

export function ShapWaterfall({ explanation }: ShapWaterfallProps) {
  const chartData = explanation.top_features.map((f) => ({
    name: `${f.feature} (${f.value})`,
    shap: f.shap_value,
    direction: f.direction,
  }));

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-white">Explainable AI (SHAP Feature Attributions)</h3>
          <p className="text-xs text-slate-400">
            Engine: <span className="font-mono text-emerald-300">{explanation.explainer_type}</span> | Base
            Risk: <span className="font-mono text-slate-200">{explanation.base_value.toFixed(4)}</span>
            {explanation.cached ? " | Cached" : ` | ${explanation.latency_ms} ms`}
          </p>
        </div>
      </div>

      <div className="h-64 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={chartData} layout="vertical" margin={{ left: 32, right: 24 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis type="number" stroke="#94a3b8" fontSize={11} />
            <YAxis type="category" dataKey="name" stroke="#cbd5e1" fontSize={11} width={140} />
            <ReferenceLine x={0} stroke="#64748b" />
            <Tooltip
              contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155" }}
              formatter={(val: number) => [val.toFixed(5), "SHAP Impact"]}
            />
            <Bar dataKey="shap" radius={[0, 4, 4, 0]}>
              {chartData.map((entry) => (
                <Cell
                  key={entry.name}
                  fill={entry.shap >= 0 ? "#f43f5e" : "#10b981"}
                />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="grid md:grid-cols-2 gap-4 text-xs">
        <div className="space-y-1.5">
          <p className="font-medium text-slate-300">Human-Readable Reason Codes</p>
          <ul className="space-y-1 text-slate-400 list-disc list-inside">
            {explanation.reason_codes.map((reason, idx) => (
              <li key={idx}>{reason}</li>
            ))}
          </ul>
        </div>
        <div className="space-y-1.5">
          <p className="font-medium text-slate-300">Top Anomaly Deviations (vs Normal Baseline)</p>
          <div className="space-y-1">
            {explanation.anomaly_drivers.map((d) => (
              <div
                key={d.feature}
                className="flex justify-between bg-slate-950/60 border border-slate-800 rounded px-2.5 py-1"
              >
                <span className="font-mono text-purple-300">
                  {d.feature} = {d.value}
                </span>
                <span className="font-mono text-slate-300">{d.deviation_z > 0 ? `+${d.deviation_z}` : d.deviation_z}σ</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
