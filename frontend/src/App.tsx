import { useEffect, useState } from "react";
import { Layout, type NavTab } from "./layouts/Layout";
import { GraphExplorer } from "./pages/GraphExplorer";
import { InvestigationCentre } from "./pages/InvestigationCentre";
import { LiveMonitor } from "./pages/LiveMonitor";
import { Login } from "./pages/Login";
import { ModelAnalytics } from "./pages/ModelAnalytics";
import { RuleAdmin } from "./pages/RuleAdmin";
import { TransactionExplorer } from "./pages/TransactionExplorer";
import { TransactionTester } from "./pages/TransactionTester";
import { apiClient, setUnauthorizedHandler, type AuthSession } from "./services/apiClient";

const STORAGE_KEY = "fraudshield_session";

function loadInitialSession(): AuthSession | null {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    return raw ? (JSON.parse(raw) as AuthSession) : null;
  } catch {
    return null;
  }
}

export function App() {
  const [session, setSession] = useState<AuthSession | null>(loadInitialSession);
  const [activeTab, setActiveTab] = useState<NavTab>("monitor");
  const [apiStatus, setApiStatus] = useState("checking");
  const [activeModel, setActiveModel] = useState("v1.0.0");

  useEffect(() => {
    setUnauthorizedHandler(() => {
      sessionStorage.removeItem(STORAGE_KEY);
      setSession(null);
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    apiClient
      .getHealthReady()
      .then((h) => {
        setApiStatus(h.status);
        const sup = h.checks.supervised_model;
        if (sup?.startsWith("ready:")) {
          setActiveModel(sup.replace("ready:", ""));
        }
      })
      .catch(() => setApiStatus("offline"));
  }, [session]);

  const handleLoginSuccess = (newSession: AuthSession) => {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(newSession));
    setSession(newSession);
    setActiveTab("monitor");
  };

  const handleLogout = () => {
    if (session) {
      void apiClient.logout(session.access_token).catch(() => {});
    }
    sessionStorage.removeItem(STORAGE_KEY);
    setSession(null);
  };

  if (!session) {
    return <Login onSuccess={handleLoginSuccess} />;
  }

  const token = session.access_token;

  return (
    <Layout
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      apiStatus={apiStatus}
      activeModel={activeModel}
      username={session.username}
      role={session.role}
      onLogout={handleLogout}
    >
      {activeTab === "monitor" && (
        <LiveMonitor apiKey={token} role={session.role} onOpenCases={() => setActiveTab("cases")} />
      )}
      {activeTab === "tester" && <TransactionTester apiKey={token} />}
      {activeTab === "rules" && <RuleAdmin apiKey={token} role={session.role} />}
      {activeTab === "explorer" && <TransactionExplorer apiKey={token} />}
      {activeTab === "graph" && <GraphExplorer apiKey={token} />}
      {activeTab === "cases" && <InvestigationCentre apiKey={token} role={session.role} />}
      {activeTab === "models" && <ModelAnalytics apiKey={token} role={session.role} />}
    </Layout>
  );
}

export default App;
