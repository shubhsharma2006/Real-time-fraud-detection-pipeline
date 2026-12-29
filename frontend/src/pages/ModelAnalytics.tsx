import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../services/apiClient";
import type {
  CaseMetrics,
  ModelCard,
  ModelCompareResult,
  ModelDriftReport,
  ModelListResponse,
} from "../types/fraud";

interface ModelAnalyticsProps {
  apiKey: string;
  role: "admin" | "analyst" | "viewer";
}

export function ModelAnalytics({ apiKey, role }: ModelAnalyticsProps) {
  const isAdmin = role === "admin";
  const [models, setModels] = useState<ModelListResponse | null>(null);
  const [card, setCard] = useState<ModelCard | null>(null);
  const [drift, setDrift] = useState<ModelDriftReport | null>(null);
  const [caseMetrics, setCaseMetrics] = useState<CaseMetrics | null>(null);
  const [champion, setChampion] = useState("v1.0.0");
  const [challenger, setChallenger] = useState("raw_payment_v1");
  const [compareResult, setCompareResult] = useState<ModelCompareResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [m, c, cm] = await Promise.all([
        apiClient.listModels(apiKey),
        apiClient.getActiveModelCard(apiKey),
        apiClient.getCaseSummary(apiKey).catch(() => null),
      ]);
      setModels(m);
      setCard(c);
      setCaseMetrics(cm);
      if (m.versions.length > 0) {
        const hasRaw = m.versions.some((v) => v.version === "raw_payment_v1");
        const driftTarget = hasRaw ? "raw_payment_v1" : m.active_version;
        apiClient
          .getModelDrift(driftTarget, apiKey)
          .then(setDrift)
          .catch(() => setDrift(null));
        setChampion(m.active_version);
        if (hasRaw) {
          setChallenger("raw_payment_v1");
        } else if (m.versions.length > 1) {
          setChallenger(m.versions[1].version);
        }
      }
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load model analytics");
    }
  }, [apiKey]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleActivate = async (version: string) => {
    try {
      await apiClient.activateModel(version, apiKey);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to switch model version");
    }
  };

  const handleCompare = async () => {
    try {
      const res = await apiClient.compareModels(champion, challenger, apiKey);
      setCompareResult(res);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to compare models");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Model Analytics & MLOps Monitoring</h2>
        <p className="text-sm text-slate-400">
          Inspect separated evaluation metrics, PSI feature drift, challenger promotion gate, and analyst feedback labels
        </p>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      {card && (
        <div className="grid sm:grid-cols-4 gap-4">
          <InfoBox label="Active Version" value={card.model_version} />
          <InfoBox label="Trained On" value={card.trained_on} />
          <InfoBox label="Features" value={String(card.feature_count)} />
          <InfoBox label="Schema Hash" value={card.schema_hash} mono />
        </div>
      )}

      {card && (
        <div className="space-y-4">
          {Object.entries(card.evaluations).map(([evalKey, engines]) => (
            <div key={evalKey} className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
              <h3 className="text-sm font-semibold text-white mb-3 uppercase tracking-wider">
                {evalKey.replace(/_/g, " ")}
              </h3>
              <div className="grid md:grid-cols-3 gap-4 text-xs">
                {Object.entries(engines).map(([engineName, metrics]) => (
                  <div
                    key={engineName}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-4 space-y-1.5"
                  >
                    <p className="font-semibold text-emerald-300 uppercase">{engineName}</p>
                    <MetricRow k="ROC-AUC" v={String(metrics.roc_auc ?? "-")} />
                    <MetricRow k="PR-AUC" v={String(metrics.pr_auc ?? "-")} />
                    <MetricRow k="Brier Score" v={String(metrics.brier_score ?? "-")} />
                    <MetricRow k="ECE" v={String(metrics.ece ?? "-")} />
                    <MetricRow k="Recall @ Top 1%" v={String(metrics.recall_at_top_1pct_capacity ?? "-")} />
                    <MetricRow k="Recall @ Top 5%" v={String(metrics.recall_at_top_5pct_capacity ?? "-")} />
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="grid lg:grid-cols-2 gap-6">
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">Feature Drift Monitor (PSI)</h3>
            {drift && (
              <span
                className={`text-xs font-semibold px-2 py-0.5 rounded ${
                  drift.overall_status === "CRITICAL"
                    ? "bg-rose-500/20 text-rose-300"
                    : drift.overall_status === "WARNING"
                      ? "bg-amber-500/20 text-amber-300"
                      : "bg-emerald-500/20 text-emerald-300"
                }`}
              >
                {drift.overall_status} (max PSI {drift.max_psi})
              </span>
            )}
          </div>
          {!drift || drift.overall_status === "NO_DATA" ? (
            <p className="text-xs text-slate-400">
              No live raw-payment samples recorded yet. Score transactions on <code>/api/v1/detect/raw</code> to compute PSI drift.
            </p>
          ) : (
            <div className="space-y-1.5 max-h-56 overflow-y-auto text-xs">
              {Object.entries(drift.features).map(([fname, f]) => (
                <div
                  key={fname}
                  className="flex items-center justify-between bg-slate-950/60 border border-slate-800 rounded px-3 py-1.5"
                >
                  <span className="font-mono text-slate-200">{fname}</span>
                  <span className="font-mono text-slate-300">
                    {f.psi} · <span className="text-emerald-300">{f.status}</span>
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5 space-y-4">
          <h3 className="text-sm font-semibold text-white">Champion vs. Challenger Promotion Gate</h3>
          {models && models.versions.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <select
                value={champion}
                onChange={(e) => setChampion(e.target.value)}
                className="px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-white"
              >
                {models.versions.map((v) => (
                  <option key={v.version} value={v.version}>
                    Champion: {v.version}
                  </option>
                ))}
              </select>
              <select
                value={challenger}
                onChange={(e) => setChallenger(e.target.value)}
                className="px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-white"
              >
                {models.versions.map((v) => (
                  <option key={v.version} value={v.version}>
                    Challenger: {v.version}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void handleCompare()}
                className="px-3 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 font-medium text-white"
              >
                Compare
              </button>
            </div>
          )}

          {compareResult && (
            <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs space-y-1.5">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-white">
                  {compareResult.challenger} vs {compareResult.champion}
                </span>
                <span
                  className={`px-2 py-0.5 rounded font-semibold ${
                    compareResult.promote ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300"
                  }`}
                >
                  {compareResult.promote ? "PROMOTE" : "REJECT"}
                </span>
              </div>
              <MetricRow k="PR-AUC Delta" v={String(compareResult.pr_auc_delta)} />
              <MetricRow k="ROC-AUC Delta" v={String(compareResult.roc_auc_delta)} />
              <MetricRow k="Block FPR Delta" v={String(compareResult.block_fpr_delta)} />
              <p className="text-slate-400 pt-1">{compareResult.reasons.join(" ")}</p>
            </div>
          )}

          <div className="border-t border-slate-800 pt-3">
            <h4 className="text-xs font-semibold text-slate-300 mb-2">
              Retraining Feedback Loop (Component 5 Dispositions)
            </h4>
            <div className="grid grid-cols-3 gap-2 text-center text-xs">
              <div className="rounded bg-slate-950/70 border border-slate-800 p-2">
                <p className="text-slate-400">Confirmed Fraud</p>
                <p className="text-base font-semibold text-rose-300">
                  {caseMetrics?.by_disposition.CONFIRMED_FRAUD ?? 0}
                </p>
              </div>
              <div className="rounded bg-slate-950/70 border border-slate-800 p-2">
                <p className="text-slate-400">False Positive</p>
                <p className="text-base font-semibold text-emerald-300">
                  {caseMetrics?.by_disposition.FALSE_POSITIVE ?? 0}
                </p>
              </div>
              <div className="rounded bg-slate-950/70 border border-slate-800 p-2">
                <p className="text-slate-400">Inconclusive</p>
                <p className="text-base font-semibold text-slate-200">
                  {caseMetrics?.by_disposition.INCONCLUSIVE ?? 0}
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>

      {models && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-5">
          <h3 className="text-sm font-semibold text-white mb-3">Registered Versions</h3>
          <div className="space-y-2 text-xs">
            {models.versions.map((v) => (
              <div
                key={v.version}
                className="flex items-center justify-between bg-slate-950/60 border border-slate-800 rounded-lg px-4 py-2.5"
              >
                <div>
                  <span className="font-mono text-white font-semibold">{v.version}</span>
                  <span className="text-slate-400 ml-3">Trained on: {v.trained_on}</span>
                </div>
                {v.is_active ? (
                  <span className="px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300 font-medium">
                    Active
                  </span>
                ) : isAdmin ? (
                  <button
                    type="button"
                    onClick={() => void handleActivate(v.version)}
                    className="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-white"
                  >
                    Activate / Rollback
                  </button>
                ) : (
                  <span className="text-slate-500">Inactive</span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function InfoBox({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4">
      <p className="text-xs text-slate-400">{label}</p>
      <p className={`text-lg font-bold text-white mt-1 ${mono ? "font-mono text-sm" : ""}`}>{value}</p>
    </div>
  );
}

function MetricRow({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between text-slate-300">
      <span className="text-slate-400">{k}</span>
      <span className="font-mono text-white">{v}</span>
    </div>
  );
}
