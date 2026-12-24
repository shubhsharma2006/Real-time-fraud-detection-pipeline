import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { RiskGauge } from "./components/RiskGauge";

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
});
