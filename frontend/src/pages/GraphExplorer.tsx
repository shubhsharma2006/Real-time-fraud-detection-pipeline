import { useCallback, useEffect, useState } from "react";
import { Network, RefreshCw, Search, ShieldAlert } from "lucide-react";
import { apiClient } from "../services/apiClient";
import type { EntityGraphResponse, EntityType, FraudRingSummary, GraphNode } from "../types/fraud";

interface GraphExplorerProps {
  apiKey: string;
}

const NODE_COLORS: Record<EntityType, string> = {
  account: "#38bdf8",
  device: "#a78bfa",
  ip: "#fbbf24",
  merchant: "#34d399",
  payment_method: "#94a3b8",
};

function computeRadialPositions(nodes: GraphNode[], width = 640, height = 380) {
  const cx = width / 2;
  const cy = height / 2;
  const positions: Record<string, { x: number; y: number }> = {};

  const hop0 = nodes.filter((n) => n.hop === 0);
  const hop1 = nodes.filter((n) => n.hop === 1);
  const hop2 = nodes.filter((n) => n.hop >= 2);

  hop0.forEach((n) => {
    positions[n.id] = { x: cx, y: cy };
  });
  hop1.forEach((n, i) => {
    const angle = (2 * Math.PI * i) / Math.max(1, hop1.length);
    positions[n.id] = { x: cx + 110 * Math.cos(angle), y: cy + 95 * Math.sin(angle) };
  });
  hop2.forEach((n, i) => {
    const angle = (2 * Math.PI * i) / Math.max(1, hop2.length) + 0.3;
    positions[n.id] = { x: cx + 225 * Math.cos(angle), y: cy + 150 * Math.sin(angle) };
  });
  return positions;
}

export function GraphExplorer({ apiKey }: GraphExplorerProps) {
  const [entityType, setEntityType] = useState<EntityType>("account");
  const [entityId, setEntityId] = useState("");
  const [rings, setRings] = useState<FraudRingSummary[]>([]);
  const [graph, setGraph] = useState<EntityGraphResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRings = useCallback(async () => {
    setError(null);
    try {
      const data = await apiClient.listFraudRings(20, apiKey);
      setRings(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load fraud rings");
    }
  }, [apiKey]);

  const inspectEntity = useCallback(
    async (type: EntityType, id: string) => {
      if (!id.trim()) return;
      setLoading(true);
      setError(null);
      try {
        const res = await apiClient.getEntityGraph(type, id.trim(), apiKey);
        setGraph(res);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load entity graph");
      } finally {
        setLoading(false);
      }
    },
    [apiKey],
  );

  useEffect(() => {
    void loadRings();
  }, [loadRings]);

  const positions = graph ? computeRadialPositions(graph.nodes) : {};

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-xl font-semibold text-white flex items-center gap-2">
            <Network className="w-5 h-5 text-emerald-400" />
            Graph Explorer
          </h2>
          <p className="text-sm text-slate-400">
            Inspect multi-hop account, device, IP, and merchant links and detected fraud rings.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadRings()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-sm text-slate-200 border border-slate-700"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh Rings
        </button>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void inspectEntity(entityType, entityId);
        }}
        className="flex flex-wrap gap-3 bg-slate-900/70 border border-slate-800 rounded-xl p-4"
      >
        <select
          value={entityType}
          onChange={(e) => setEntityType(e.target.value as EntityType)}
          className="px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100"
        >
          <option value="account">Account</option>
          <option value="device">Device</option>
          <option value="ip">IP Address</option>
          <option value="merchant">Merchant</option>
          <option value="payment_method">Payment Method</option>
        </select>
        <input
          type="text"
          value={entityId}
          onChange={(e) => setEntityId(e.target.value)}
          placeholder="Enter entity ID (e.g. acct_123 or dev_shared)"
          className="flex-1 min-w-[220px] px-3 py-2 rounded-lg bg-slate-950 border border-slate-700 text-sm text-slate-100"
        />
        <button
          type="submit"
          disabled={loading || !entityId.trim()}
          className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-sm font-medium text-white"
        >
          <Search className="w-4 h-4" />
          {loading ? "Loading..." : "Explore"}
        </button>
      </form>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-3">
          <h3 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-rose-400" />
            Suspicious Rings ({rings.length})
          </h3>
          {rings.length === 0 ? (
            <p className="text-xs text-slate-500">
              No multi-account rings detected yet. Score transactions sharing a device or IP to populate the graph.
            </p>
          ) : (
            <div className="space-y-2 max-h-[380px] overflow-y-auto pr-1">
              {rings.map((ring) => (
                <button
                  key={`${ring.hub_type}:${ring.hub_id}`}
                  type="button"
                  onClick={() => {
                    setEntityType(ring.hub_type);
                    setEntityId(ring.hub_id);
                    void inspectEntity(ring.hub_type, ring.hub_id);
                  }}
                  className="w-full text-left p-3 rounded-lg bg-slate-950/70 hover:bg-slate-800/80 border border-slate-800 transition-colors"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-mono text-slate-200 truncate">
                      {ring.hub_type}:{ring.hub_id}
                    </span>
                    <span
                      className={`text-xs font-semibold px-1.5 py-0.5 rounded ${
                        ring.fraud_count > 0
                          ? "bg-rose-500/20 text-rose-300"
                          : "bg-amber-500/20 text-amber-300"
                      }`}
                    >
                      {(ring.risk_score * 100).toFixed(0)}%
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1">
                    {ring.account_count} accounts · {ring.tx_count} txns · {ring.fraud_count} blocked
                  </p>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-2 bg-slate-900/70 border border-slate-800 rounded-xl p-4 space-y-4">
          {!graph ? (
            <div className="h-[380px] flex items-center justify-center text-sm text-slate-500">
              Select a suspicious ring or search an entity to render its 2-hop subgraph.
            </div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <span className="text-sm font-mono text-white">
                    {graph.root_type}:{graph.root_id}
                  </span>
                  <span className="ml-3 text-xs text-slate-400">
                    {graph.nodes.length} nodes · {graph.edges.length} edges
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  {graph.ring_detected && (
                    <span className="text-xs font-semibold px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 border border-rose-500/30">
                      FRAUD RING DETECTED
                    </span>
                  )}
                  <span className="text-xs font-semibold px-2 py-0.5 rounded bg-slate-800 text-slate-200">
                    Risk: {(graph.risk_score * 100).toFixed(0)}%
                  </span>
                </div>
              </div>

              <svg
                viewBox="0 0 640 380"
                className="w-full h-[340px] bg-slate-950/60 rounded-lg border border-slate-800"
              >
                {graph.edges.map((edge, idx) => {
                  const p1 = positions[edge.src];
                  const p2 = positions[edge.dst];
                  if (!p1 || !p2) return null;
                  return (
                    <line
                      key={`${edge.src}-${edge.dst}-${idx}`}
                      x1={p1.x}
                      y1={p1.y}
                      x2={p2.x}
                      y2={p2.y}
                      stroke={edge.fraud_count > 0 ? "#fb7185" : "#475569"}
                      strokeWidth={edge.fraud_count > 0 ? 2.2 : 1.2}
                      strokeOpacity={0.85}
                    />
                  );
                })}
                {graph.nodes.map((node) => {
                  const pos = positions[node.id];
                  if (!pos) return null;
                  const fill = node.fraud_count > 0 ? "#f43f5e" : NODE_COLORS[node.entity_type];
                  return (
                    <g key={node.id} transform={`translate(${pos.x}, ${pos.y})`}>
                      <circle
                        r={node.hop === 0 ? 18 : 13}
                        fill={fill}
                        fillOpacity={0.22}
                        stroke={fill}
                        strokeWidth={node.hop === 0 ? 2.5 : 1.5}
                      />
                      <text
                        y={node.hop === 0 ? 30 : 24}
                        textAnchor="middle"
                        fill="#cbd5e1"
                        fontSize="10"
                        fontFamily="monospace"
                      >
                        {node.entity_id.length > 14 ? `${node.entity_id.slice(0, 12)}…` : node.entity_id}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
