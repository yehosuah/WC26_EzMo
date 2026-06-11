import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PerformanceDashboard } from "@/components/model/PerformanceDashboard";

const performancePayload = {
  generated_at: "2026-06-23T12:00:00Z",
  summary: {
    scored_predictions: 3,
    best_model_key: "active_model",
    warnings_count: 1
  },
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
      metrics: { log_loss: 0.81, brier_score: 0.50, ranked_probability_score: 0.26 }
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
  rolling_metrics: [
    {
      model_key: "active_model",
      metric_name: "log_loss",
      metric_value: 0.72,
      sample_count: 3,
      window_start: "2026-06-10T12:00:00Z",
      window_end: "2026-06-10T12:00:00Z"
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
  worst_calls: [],
  warnings: [
    {
      severity: "warning",
      code: "small_sample",
      message: "Calibration sample is small."
    }
  ]
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("PerformanceDashboard", () => {
  it("loads model-vs-baseline performance from the API", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => performancePayload
    } as Response);

    render(<PerformanceDashboard />);

    expect(await screen.findByText("Model Performance")).toBeInTheDocument();
    expect(screen.getByText("Active model")).toBeInTheDocument();
    expect(screen.getByText("Elo-only baseline")).toBeInTheDocument();
    expect(screen.getByText("Poisson-only baseline")).toBeInTheDocument();
    expect(screen.getByText("United States vs Germany")).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/model/performance"),
      expect.objectContaining({ cache: "no-store" })
    );
  });
});
