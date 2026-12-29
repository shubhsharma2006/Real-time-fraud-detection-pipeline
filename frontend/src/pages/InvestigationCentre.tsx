import { useCallback, useEffect, useState } from "react";
import { Briefcase, Plus, RefreshCw } from "lucide-react";
import { apiClient } from "../services/apiClient";
import type {
  CaseDetail,
  CaseDisposition,
  CaseMetrics,
  CasePriority,
  CaseSummary,
} from "../types/fraud";

interface InvestigationCentreProps {
  apiKey: string;
  role: "admin" | "analyst" | "viewer";
}

export function InvestigationCentre({ apiKey, role }: InvestigationCentreProps) {
  const canEdit = role === "admin" || role === "analyst";
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [metrics, setMetrics] = useState<CaseMetrics | null>(null);
  const [selected, setSelected] = useState<CaseDetail | null>(null);
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [error, setError] = useState<string | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newAccount, setNewAccount] = useState("");
  const [newPriority, setNewPriority] = useState<CasePriority>("HIGH");
  const [newAlertId, setNewAlertId] = useState("");

  const [noteBody, setNoteBody] = useState("");
  const [assignee, setAssignee] = useState("");
  const [disposition, setDisposition] = useState<CaseDisposition>("CONFIRMED_FRAUD");

  const loadQueue = useCallback(async () => {
    setError(null);
    try {
      const [listRes, summaryRes] = await Promise.all([
        apiClient.listCases(statusFilter === "ALL" ? undefined : statusFilter, apiKey),
        apiClient.getCaseSummary(apiKey),
      ]);
      setCases(listRes.items);
      setMetrics(summaryRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load cases");
    }
  }, [apiKey, statusFilter]);

  const openCase = useCallback(
    async (caseId: string) => {
      setError(null);
      try {
        const detail = await apiClient.getCaseDetail(caseId, apiKey);
        setSelected(detail);
        setAssignee(detail.assigned_to ?? "");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load case detail");
      }
    },
    [apiKey],
  );

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTitle.trim() || !newAccount.trim()) return;
    setError(null);
    try {
      const created = await apiClient.createCase(
        {
          title: newTitle.trim(),
          account_id: newAccount.trim(),
          priority: newPriority,
          alert_ids: newAlertId.trim() ? [newAlertId.trim()] : [],
        },
        apiKey,
      );
      setNewTitle("");
      setNewAccount("");
      setNewAlertId("");
      setShowCreate(false);
      setSelected(created);
      await loadQueue();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create case");
    }
  };

  const handleAssign = async () => {
    if (!selected || !assignee.trim()) return;
    const updated = await apiClient.assignCase(selected.case_id, assignee.trim(), apiKey);
    setSelected(updated);
    await loadQueue();
  };

  const handleEscalate = async () => {
    if (!selected) return;
    const updated = await apiClient.updateCaseStatus(selected.case_id, "ESCALATED", apiKey);
    setSelected(updated);
    await loadQueue();
  };

  const handleAddNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected || !noteBody.trim()) return;
    const updated = await apiClient.addCaseNote(selected.case_id, noteBody.trim(), apiKey);
    setNoteBody("");
    setSelected(updated);
    await loadQueue();
  };

  const handleClose = async () => {
    if (!selected) return;
    const updated = await apiClient.closeCase(selected.case_id, disposition, apiKey);
    setSelected(updated);
    await loadQueue();
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-white flex items-center gap-2">
            <Briefcase className="w-5 h-5 text-emerald-400" />
            Fraud Investigation Centre
          </h2>
          <p className="text-sm text-slate-400">
            Manage analyst cases, linked alerts, evidence notes, and feedback dispositions.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void loadQueue()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-sm text-slate-200 border border-slate-700"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
          {canEdit && (
            <button
              type="button"
              onClick={() => setShowCreate((v) => !v)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-sm font-medium text-white"
            >
              <Plus className="w-4 h-4" />
              New Case
            </button>
          )}
        </div>
      </div>

      {metrics && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          {[
            ["Open", metrics.by_status.OPEN ?? 0, "text-amber-300"],
            ["In Review", metrics.by_status.IN_REVIEW ?? 0, "text-sky-300"],
            ["Escalated", metrics.by_status.ESCALATED ?? 0, "text-rose-300"],
            ["Confirmed Fraud", metrics.by_disposition.CONFIRMED_FRAUD ?? 0, "text-rose-400"],
            ["False Positive", metrics.by_disposition.FALSE_POSITIVE ?? 0, "text-emerald-300"],
          ].map(([label, val, cls]) => (
            <div key={String(label)} className="bg-slate-900/70 border border-slate-800 rounded-xl p-3">
              <p className="text-xs text-slate-400">{label}</p>
              <p className={`text-2xl font-semibold mt-1 ${cls}`}>{val}</p>
            </div>
          ))}
        </div>
      )}

      {showCreate && canEdit && (
        <form onSubmit={(e) => void handleCreate(e)} className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 grid grid-cols-1 md:grid-cols-4 gap-3">
          <input
            value={newTitle}
            onChange={(e) => setNewTitle(e.target.value)}
            placeholder="Case title"
            required
            className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-white"
          />
          <input
            value={newAccount}
            onChange={(e) => setNewAccount(e.target.value)}
            placeholder="Account ID"
            required
            className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-white"
          />
          <select
            value={newPriority}
            onChange={(e) => setNewPriority(e.target.value as CasePriority)}
            className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-white"
          >
            <option value="LOW">LOW</option>
            <option value="MEDIUM">MEDIUM</option>
            <option value="HIGH">HIGH</option>
            <option value="CRITICAL">CRITICAL</option>
          </select>
          <div className="flex gap-2">
            <input
              value={newAlertId}
              onChange={(e) => setNewAlertId(e.target.value)}
              placeholder="Alert ID (optional)"
              className="flex-1 min-w-0 px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-white"
            />
            <button type="submit" className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-sm font-medium text-white">
              Create
            </button>
          </div>
        </form>
      )}

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-200">Case Queue ({cases.length})</h3>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="px-2 py-1 rounded bg-slate-950 border border-slate-700 text-xs text-slate-200"
            >
              <option value="ALL">All</option>
              <option value="OPEN">OPEN</option>
              <option value="IN_REVIEW">IN_REVIEW</option>
              <option value="ESCALATED">ESCALATED</option>
              <option value="CLOSED">CLOSED</option>
            </select>
          </div>
          {cases.length === 0 ? (
            <p className="text-xs text-slate-500">No investigation cases match this filter.</p>
          ) : (
            <div className="space-y-2 max-h-[420px] overflow-y-auto pr-1">
              {cases.map((c) => (
                <button
                  key={c.case_id}
                  type="button"
                  onClick={() => void openCase(c.case_id)}
                  className={`w-full text-left p-3 rounded-lg border transition-colors ${
                    selected?.case_id === c.case_id
                      ? "bg-slate-800 border-emerald-500/50"
                      : "bg-slate-950/70 hover:bg-slate-800/70 border-slate-800"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-medium text-white truncate">{c.title}</span>
                    <span className="text-[11px] font-semibold px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                      {c.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1">
                    {c.account_id} · {c.priority}
                    {c.disposition ? ` · ${c.disposition}` : ""}
                  </p>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-2 bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-4">
          {!selected ? (
            <div className="h-[360px] flex items-center justify-center text-sm text-slate-500">
              Select a case from the queue to review evidence, notes, and audit history.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <h3 className="text-base font-semibold text-white">{selected.title}</h3>
                  <p className="text-xs text-slate-400 font-mono">
                    {selected.case_id} · {selected.account_id} · Priority {selected.priority}
                  </p>
                </div>
                <span className="text-xs font-semibold px-2 py-1 rounded bg-slate-800 text-emerald-300">
                  {selected.status}
                  {selected.disposition ? ` (${selected.disposition})` : ""}
                </span>
              </div>

              {canEdit && selected.status !== "CLOSED" && (
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    value={assignee}
                    onChange={(e) => setAssignee(e.target.value)}
                    placeholder="Assign analyst username"
                    className="px-2.5 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                  />
                  <button type="button" onClick={() => void handleAssign()} className="px-3 py-1.5 rounded bg-sky-600 hover:bg-sky-500 text-xs text-white">
                    Assign
                  </button>
                  <button type="button" onClick={() => void handleEscalate()} className="px-3 py-1.5 rounded bg-amber-600 hover:bg-amber-500 text-xs text-white">
                    Escalate
                  </button>
                  <select
                    value={disposition}
                    onChange={(e) => setDisposition(e.target.value as CaseDisposition)}
                    className="px-2 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                  >
                    <option value="CONFIRMED_FRAUD">CONFIRMED_FRAUD</option>
                    <option value="FALSE_POSITIVE">FALSE_POSITIVE</option>
                    <option value="INCONCLUSIVE">INCONCLUSIVE</option>
                  </select>
                  <button type="button" onClick={() => void handleClose()} className="px-3 py-1.5 rounded bg-rose-600 hover:bg-rose-500 text-xs text-white">
                    Close Case
                  </button>
                </div>
              )}

              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                  Linked Evidence ({selected.links.length})
                </h4>
                <div className="flex flex-wrap gap-2">
                  {selected.links.map((l) => (
                    <span key={l.id} className="text-xs font-mono px-2 py-1 rounded bg-slate-950 border border-slate-800 text-slate-300">
                      {l.alert_id ? `alert:${l.alert_id}` : `txn:${l.transaction_id}`}
                    </span>
                  ))}
                  {selected.links.length === 0 && <span className="text-xs text-slate-500">No linked alerts or transactions.</span>}
                </div>
              </div>

              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                  Notes ({selected.notes.length})
                </h4>
                <div className="space-y-2 max-h-36 overflow-y-auto mb-2">
                  {selected.notes.map((n) => (
                    <div key={n.note_id} className="p-2.5 rounded-lg bg-slate-950/70 border border-slate-800 text-xs">
                      <span className="font-semibold text-emerald-300">{n.author}</span>
                      <p className="text-slate-200 mt-0.5">{n.body}</p>
                    </div>
                  ))}
                </div>
                {canEdit && selected.status !== "CLOSED" && (
                  <form onSubmit={(e) => void handleAddNote(e)} className="flex gap-2">
                    <input
                      value={noteBody}
                      onChange={(e) => setNoteBody(e.target.value)}
                      placeholder="Add investigation evidence note..."
                      className="flex-1 px-3 py-1.5 rounded bg-slate-950 border border-slate-700 text-xs text-white"
                    />
                    <button type="submit" className="px-3 py-1.5 rounded bg-emerald-600 hover:bg-emerald-500 text-xs text-white">
                      Add Note
                    </button>
                  </form>
                )}
              </div>

              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-slate-400 mb-2">
                  Audit Trail ({selected.audit_log.length})
                </h4>
                <div className="space-y-1 max-h-28 overflow-y-auto text-[11px] font-mono text-slate-400">
                  {selected.audit_log.map((a) => (
                    <div key={a.audit_id}>
                      [{a.action}] by {a.actor} — {JSON.stringify(a.details)}
                    </div>
                  ))}
                </div>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
