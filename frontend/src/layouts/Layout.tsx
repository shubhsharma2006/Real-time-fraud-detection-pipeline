import type { ReactNode } from "react";
import {
  Activity,
  Briefcase,
  Cpu,
  FlaskConical,
  LogOut,
  Network,
  Search,
  Shield,
  SlidersHorizontal,
} from "lucide-react";

export type NavTab = "monitor" | "tester" | "rules" | "explorer" | "graph" | "cases" | "models";

interface LayoutProps {
  activeTab: NavTab;
  onSelectTab: (tab: NavTab) => void;
  apiStatus: string;
  activeModel: string;
  username: string;
  role: "admin" | "analyst" | "viewer";
  onLogout: () => void;
  children: ReactNode;
}

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: typeof Activity; minRole?: "analyst" }> = [
  { id: "monitor", label: "Live Monitor", icon: Activity },
  { id: "tester", label: "Transaction Tester", icon: FlaskConical, minRole: "analyst" },
  { id: "rules", label: "Rule Admin", icon: SlidersHorizontal },
  { id: "explorer", label: "Transaction Explorer", icon: Search },
  { id: "graph", label: "Graph Explorer", icon: Network },
  { id: "cases", label: "Investigation Centre", icon: Briefcase },
  { id: "models", label: "Model Analytics", icon: Cpu },
];

export function Layout({
  activeTab,
  onSelectTab,
  apiStatus,
  activeModel,
  username,
  role,
  onLogout,
  children,
}: LayoutProps) {
  const visibleItems = NAV_ITEMS.filter((item) => !(item.minRole === "analyst" && role === "viewer"));

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex">
      <aside className="w-64 shrink-0 border-r border-slate-800 bg-slate-900/70 flex flex-col justify-between p-4">
        <div>
          <div className="flex items-center gap-2.5 px-2 py-3 mb-6 border-b border-slate-800">
            <div className="p-2 rounded-lg bg-emerald-500/15 text-emerald-400">
              <Shield className="w-6 h-6" />
            </div>
            <div>
              <h1 className="font-semibold text-base tracking-tight text-white">FraudShield AI</h1>
              <p className="text-xs text-slate-400">Hybrid Detection v1.1</p>
            </div>
          </div>

          <nav className="space-y-1">
            {visibleItems.map(({ id, label, icon: Icon }) => {
              const active = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => onSelectTab(id)}
                  className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                    active
                      ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/30"
                      : "text-slate-300 hover:bg-slate-800/70 hover:text-white"
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {label}
                </button>
              );
            })}
          </nav>
        </div>

        <div className="space-y-3 pt-4 border-t border-slate-800 text-xs">
          <div className="flex items-center justify-between">
            <div>
              <p className="text-slate-200 font-medium">{username}</p>
              <p className="text-[11px] uppercase tracking-wider text-emerald-400">{role}</p>
            </div>
            <button
              type="button"
              onClick={onLogout}
              title="Sign out"
              className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
          <div className="flex items-center justify-between text-slate-400">
            <span>API Status</span>
            <span
              className={`px-2 py-0.5 rounded-full font-medium ${
                apiStatus === "ready"
                  ? "bg-emerald-500/15 text-emerald-400"
                  : apiStatus === "degraded"
                    ? "bg-amber-500/15 text-amber-400"
                    : "bg-rose-500/15 text-rose-400"
              }`}
            >
              {apiStatus}
            </span>
          </div>
          <div className="flex items-center justify-between text-slate-400">
            <span>Active Model</span>
            <span className="font-mono text-slate-200">{activeModel}</span>
          </div>
        </div>
      </aside>

      <main className="flex-1 overflow-y-auto p-6 lg:p-8">{children}</main>
    </div>
  );
}
