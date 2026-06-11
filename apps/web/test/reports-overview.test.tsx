import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReportsOverview } from "@/components/reports/ReportsOverview";

const reportsPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  headline: "Stage 3 model quality report",
  kpis: [
    { label: "Scored predictions", value: "3", status: "watch" },
    { label: "Active log loss", value: "0.720", status: "ok" }
  ],
  model_comparison: [
    {
      model_key: "active_model",
      label: "Active model",
      model_version: "wdl_snapshot_v0",
      calibration_version: "uncalibrated_v0",
      sample_count: 3,
      metrics: { log_loss: 0.72, brier_score: 0.44, ranked_probability_score: 0.21 }
    },
    {
      model_key: "elo_only",
      label: "Elo-only baseline",
      model_version: "elo",
      calibration_version: "component_baseline",
      sample_count: 3,
      metrics: { log_loss: 0.81, brier_score: 0.5, ranked_probability_score: 0.26 }
    },
    {
      model_key: "poisson_only",
      label: "Poisson-only baseline",
      model_version: "poisson_score_model",
      calibration_version: "component_baseline",
      sample_count: 3,
      metrics: { log_loss: 0.77, brier_score: 0.48, ranked_probability_score: 0.24 }
    }
  ],
  best_calls: [
    {
      prediction_id: "pred_1",
      match_id: "match_1",
      home_team: "United States",
      away_team: "Germany",
      kickoff_at: "2026-06-20T19:00:00Z",
      predicted_class: "H",
      result_wdl: "H",
      confidence: "medium",
      top_probability: 0.52,
      log_loss: 0.65,
      brier_score: 0.39,
      ranked_probability_score: 0.18
    }
  ],
  worst_calls: [
    {
      prediction_id: "pred_2",
      match_id: "match_2",
      home_team: "Brazil",
      away_team: "Japan",
      kickoff_at: "2026-06-22T23:00:00Z",
      predicted_class: "A",
      result_wdl: "H",
      confidence: "medium",
      top_probability: 0.51,
      log_loss: 1.2,
      brier_score: 0.7,
      ranked_probability_score: 0.4
    }
  ],
  warnings: [{ severity: "warning", code: "small_sample", message: "Sample is small." }]
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("ReportsOverview", () => {
  it("loads report KPIs best calls worst calls and warnings from the API", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => reportsPayload
    } as Response);

    render(<ReportsOverview />);

    expect(await screen.findByText("Stage 3 model quality report")).toBeInTheDocument();
    expect(screen.getByText("Scored predictions")).toBeInTheDocument();
    expect(screen.getByText("Best calls")).toBeInTheDocument();
    expect(screen.getByText("Worst calls")).toBeInTheDocument();
    expect(screen.getByText("Sample is small.")).toBeInTheDocument();
  });
});
