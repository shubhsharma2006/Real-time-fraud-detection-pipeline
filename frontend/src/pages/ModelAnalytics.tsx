import { useCallback, useEffect, useState } from "react";
import { apiClient } from "../services/apiClient";
import type { ModelCard, ModelListResponse } from "../types/fraud";

interface ModelAnalyticsProps {
  apiKey: string;
  role: "admin" | "analyst" | "viewer";
}

export function ModelAnalytics({ apiKey, role }: ModelAnalyticsProps) {
  const isAdmin = role === "admin";
  const [models, setModels] = useState<ModelListResponse | null>(null);
  const [card, setCard] = useState<ModelCard | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [m, c] = await Promise.all([
        apiClient.listModels(apiKey),
        apiClient.getActiveModelCard(apiKey),
      ]);
      setModels(m);
      setCard(c);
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

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-white">Model Analytics & Registry</h2>
        <p className="text-sm text-slate-400">
          Inspect separated Public/Synthetic evaluation metrics, SHA-256 integrity, and version rollback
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
