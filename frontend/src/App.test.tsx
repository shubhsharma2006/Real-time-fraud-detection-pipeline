import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { RiskGauge } from "./components/RiskGauge";
import { ShapWaterfall } from "./components/ShapWaterfall";
import { GraphExplorer } from "./pages/GraphExplorer";
import { InvestigationCentre } from "./pages/InvestigationCentre";
import { LiveMonitor } from "./pages/LiveMonitor";
import { ModelAnalytics } from "./pages/ModelAnalytics";

describe("FraudShield Frontend", () => {
  beforeEach(() => {
    sessionStorage.clear();
  });

  it("renders RiskGauge with score and decision badge", () => {
    render(<RiskGauge score={0.82} decision="BLOCK" latencyMs={4.2} />);
    expect(screen.getByText("82.0%")).toBeInTheDocument();
    expect(screen.getByText("BLOCK")).toBeInTheDocument();
    expect(screen.getByText("4.2 ms")).toBeInTheDocument();
  });

  it("renders Login screen when unauthenticated", () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve({ status: "ready", checks: {} }),
        }),
      ),
    );
    render(<App />);
    expect(screen.getByText("FraudShield AI")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign In/i })).toBeInTheDocument();
  });

  it("renders navigation shell when authenticated as analyst", () => {
    sessionStorage.setItem(
      "fraudshield_session",
      JSON.stringify({ access_token: "jwt.test.token", username: "analyst", role: "analyst" }),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              status: "ready",
              service: "FraudShield AI",
              version: "1.0.0",
              checks: { supervised_model: "ready:v1.0.0" },
              requests_total: 0,
              errors_total: 0,
              decisions: {},
              avg_latency_ms: 0,
              max_latency_ms: 0,
              items: [],
              total: 0,
            }),
        }),
      ),
    );
    render(<App />);
    expect(screen.getByRole("button", { name: /Transaction Tester/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Rule Admin/i })).toBeInTheDocument();
  });

  it("hides Acknowledge button for viewer role in LiveMonitor", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        if (url.includes("/api/v1/stream/events")) {
          return new Promise(() => {}); // keep stream pending in unit test
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              requests_total: 1,
              errors_total: 0,
              decisions: { BLOCK: 1 },
              avg_latency_ms: 10,
              max_latency_ms: 10,
              items: [
                {
                  alert_id: "a1",
                  event_id: "e1",
                  transaction_id: "t1",
                  alert_type: "HIGH_RISK_TRANSACTION",
                  account_id: "acct_1",
                  device_id: "dev_1",
                  ip_address: "1.1.1.1",
                  severity: "CRITICAL",
                  risk_score: 0.92,
                  decision: "BLOCK",
                  reason: "High risk",
                  metadata: {},
                  status: "OPEN",
                  acknowledged_by: null,
                  acknowledged_at: null,
                  resolved_by: null,
                  resolved_at: null,
                  created_at: new Date().toISOString(),
                  updated_at: new Date().toISOString(),
                },
              ],
              total: 1,
            }),
        });
      }),
    );

    render(<LiveMonitor apiKey="jwt.viewer" role="viewer" />);
    expect(await screen.findByText("HIGH_RISK_TRANSACTION")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Acknowledge/i })).not.toBeInTheDocument();
  });

  it("renders ShapWaterfall with reason codes and anomaly drivers", () => {
    render(
      <ShapWaterfall
        explanation={{
          transaction_id: "txn-xai-1",
          decision: "BLOCK",
          final_risk_score: 0.91,
          base_value: 0.0123,
          explainer_type: "tree_shap",
          top_features: [
            { feature: "V14", value: -3.1, shap_value: 0.25, direction: "INCREASES_RISK" },
          ],
          anomaly_drivers: [{ feature: "V14", value: -3.1, deviation_z: -4.2 }],
          reason_codes: ["V14 (-3.1) increased supervised fraud risk (+0.2500)"],
          triggered_rules: [],
          model_version: "v1.0.0",
          cached: false,
          latency_ms: 8.5,
        }}
      />,
    );
    expect(screen.getByText(/Explainable AI \(SHAP Feature Attributions\)/i)).toBeInTheDocument();
    expect(screen.getByText(/V14 \(-3.1\) increased supervised fraud risk/i)).toBeInTheDocument();
  });

  it("renders GraphExplorer with suspicious fraud rings", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        status: 200,
        json: () =>
          Promise.resolve([
            {
              hub_type: "device",
              hub_id: "dev_ring_1",
              account_count: 3,
              tx_count: 5,
              fraud_count: 2,
              risk_score: 0.85,
              sample_accounts: ["acct_1", "acct_2", "acct_3"],
              last_seen_at: new Date().toISOString(),
            },
          ]),
      }),
    );

    render(<GraphExplorer apiKey="jwt.viewer" />);
    expect(await screen.findByText(/device:dev_ring_1/i)).toBeInTheDocument();
    expect(screen.getByText(/3 accounts/i)).toBeInTheDocument();
  });

  it("renders InvestigationCentre and hides New Case for viewer", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        if (String(url).includes("/summary")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: () =>
              Promise.resolve({
                total: 1,
                by_status: { OPEN: 1, IN_REVIEW: 0, ESCALATED: 0, CLOSED: 0 },
                by_disposition: { CONFIRMED_FRAUD: 0, FALSE_POSITIVE: 0, INCONCLUSIVE: 0 },
              }),
          });
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              items: [
                {
                  case_id: "case_1",
                  title: "Ring Investigation",
                  account_id: "acct_1",
                  priority: "HIGH",
                  status: "OPEN",
                  assigned_to: null,
                  disposition: null,
                  summary: "",
                  created_by: "analyst",
                  created_at: new Date().toISOString(),
                  updated_at: new Date().toISOString(),
                  closed_by: null,
                  closed_at: null,
                },
              ],
              total: 1,
              limit: 50,
              offset: 0,
            }),
        });
      }),
    );

    render(<InvestigationCentre apiKey="jwt.viewer" role="viewer" />);
    expect(await screen.findByText("Ring Investigation")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /New Case/i })).not.toBeInTheDocument();
  });

  it("renders ModelAnalytics with PSI drift and Component 5 feedback counts", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) => {
        const u = String(url);
        if (u.includes("/api/v1/models/active")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: () =>
              Promise.resolve({
                model_version: "v1.0.0",
                created_at: new Date().toISOString(),
                trained_on: "PUBLIC",
                schema_hash: "abc123",
                feature_count: 35,
                fusion_config: {},
                checksums_sha256: {},
                evaluations: {},
              }),
          });
        }
        if (u.includes("/drift")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: () =>
              Promise.resolve({
                overall_status: "STABLE",
                max_psi: 0.032,
                n_samples: 120,
                features: { amount_usd: { psi: 0.032, status: "STABLE" } },
              }),
          });
        }
        if (u.includes("/cases/summary")) {
          return Promise.resolve({
            ok: true,
            status: 200,
            json: () =>
              Promise.resolve({
                total: 4,
                by_status: { OPEN: 1, IN_REVIEW: 0, ESCALATED: 0, CLOSED: 3 },
                by_disposition: { CONFIRMED_FRAUD: 2, FALSE_POSITIVE: 1, INCONCLUSIVE: 0 },
              }),
          });
        }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () =>
            Promise.resolve({
              active_version: "v1.0.0",
              versions: [{ version: "v1.0.0", is_active: true, trained_on: "PUBLIC", created_at: "", schema_hash: "abc" }],
            }),
        });
      }),
    );

    render(<ModelAnalytics apiKey="jwt.viewer" role="viewer" />);
    expect(await screen.findByText(/STABLE \(max PSI 0\.032\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Confirmed Fraud/i)).toBeInTheDocument();
  });
});
