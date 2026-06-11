import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ModelCommandCenter } from "@/components/model/ModelCommandCenter";

const runsPayload = {
  generated_at: "2026-06-23T12:02:00Z",
  runs: [
    {
      run_id: "run_stage5_latest",
      model_version: "wdl_snapshot_v0",
      feature_version: "stage5_chemistry_matchup_v0",
      calibration_version: "uncalibrated_v0",
      started_at: "2026-06-23T12:01:00Z",
      completed_at: "2026-06-23T12:01:30Z",
      status: "completed",
      predictions_count: 104,
      metadata: {
        completed_matches_used: 8217,
        matches_predicted: 104
      }
    },
    {
      run_id: "run_stage5_calibrated",
      model_version: "wdl_snapshot_v0",
      feature_version: "stage5_chemistry_matchup_v0",
      calibration_version: "cal_20260623_120000",
      started_at: "2026-06-23T12:00:00Z",
      completed_at: "2026-06-23T12:00:30Z",
      status: "completed",
      predictions_count: 104,
      metadata: {
        calibration: {
          version: "cal_20260623_120000",
          is_trained: true
        }
      }
    }
  ]
};

const calibrationPayload = {
  generated_at: "2026-06-23T12:03:00Z",
  sample_count: 8217,
  draw_calibration_error: 0.035,
  classwise_buckets: [
    {
      outcome_class: "H",
      bucket_index: 4,
      label: "40%-50%",
      lower_bound: 0.4,
      upper_bound: 0.5,
      count: 4106,
      avg_predicted: 0.45,
      observed_rate: 0.51,
      calibration_error: 0.06
    },
    {
      outcome_class: "D",
      bucket_index: 2,
      label: "20%-30%",
      lower_bound: 0.2,
      upper_bound: 0.3,
      count: 8217,
      avg_predicted: 0.27,
      observed_rate: 0.23,
      calibration_error: 0.04
    },
    {
      outcome_class: "A",
      bucket_index: 3,
      label: "30%-40%",
      lower_bound: 0.3,
      upper_bound: 0.4,
      count: 4271,
      avg_predicted: 0.33,
      observed_rate: 0.29,
      calibration_error: 0.04
    }
  ],
  confidence_buckets: [],
  warnings: []
};

const performancePayload = {
  generated_at: "2026-06-23T12:04:00Z",
  summary: {
    scored_predictions: 8217,
    best_model_key: "active_model",
    warnings_count: 0
  },
  model_comparison: [
    {
      model_key: "active_model",
      label: "Active model",
      model_version: "wdl_snapshot_v0",
      calibration_version: "cal_20260623_120000",
      sample_count: 8217,
      metrics: { log_loss: 0.72, brier_score: 0.44, ranked_probability_score: 0.21 }
    }
  ],
  rolling_metrics: [],
  best_calls: [],
  worst_calls: [],
  warnings: []
};

const summaryPayload = {
  generated_at: "2026-06-23T12:05:00Z",
  tournament: {
    id: "comp_demo_wc26",
    slug: "demo_wc26",
    name: "FIFA World Cup 2026"
  },
  latest_run: runsPayload.runs[0],
  prediction_coverage: {
    total_scheduled: 104,
    predicted_scheduled: 99,
    missing_scheduled: 5,
    coverage_rate: 0.951923
  },
  calibration_mismatch: {
    is_mismatch: true,
    latest_run_calibration: "uncalibrated_v0",
    latest_trained_calibration: "cal_20260623_120000",
    severity: "warning",
    message: "Current tournament slate is uncalibrated while a trained calibration is available."
  },
  disagreements: [
    {
      match_id: "match_usa_wales",
      home_team: "United States",
      away_team: "Wales",
      kickoff_at: "2026-06-12T01:00:00Z",
      disagreement_type: "model_vs_baseline",
      baseline: "poisson_score_model",
      gap: 0.142857,
      largest_delta_class: "H",
      model_top_class: "H",
      baseline_top_class: "H",
      review_label: "Review candidate",
      review_reason: "Final model differs from poisson score model by 14.3% mostly on home probability; inspect calibration and component drivers before treating confidence as stable.",
      model_probabilities: { p_home: 0.52, p_draw: 0.27, p_away: 0.21 },
      baseline_probabilities: { p_home: 0.41, p_draw: 0.31, p_away: 0.28 }
    }
  ],
  stale_inputs: [
    {
      match_id: "match_mex_kor",
      home_team: "Mexico",
      away_team: "Korea Republic",
      kickoff_at: "2026-06-13T02:00:00Z",
      code: "lineup_snapshot_missing",
      severity: "warning",
      input_name: "Lineup snapshot",
      message: "Current prediction is missing lineup inputs."
    }
  ],
  warnings: [
    {
      severity: "warning",
      code: "calibration_mismatch",
      message: "Current tournament slate is uncalibrated while a trained calibration is available."
    }
  ]
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("ModelCommandCenter", () => {
  it("surfaces latest model run, latest trained calibration, and calibration mismatch", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      const payload = url.includes("/api/model/summary")
        ? summaryPayload
        : url.includes("/api/model/runs")
        ? runsPayload
        : url.includes("/api/model/calibration")
          ? calibrationPayload
          : performancePayload;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => payload
      } as Response);
    });

    render(<ModelCommandCenter />);

    expect(await screen.findByRole("heading", { name: "Model Command Center" })).toBeInTheDocument();
    expect(requestedUrls.some((url) => url.includes("/api/model/summary"))).toBe(true);
    expect(screen.getByText("World Cup 2026 only")).toBeInTheDocument();
    expect(screen.getByText("Current tournament slate")).toBeInTheDocument();
    expect(screen.getByText("95.2%")).toBeInTheDocument();
    expect(screen.getByText("Model vs baseline")).toBeInTheDocument();
    expect(screen.getByText("Review candidate")).toBeInTheDocument();
    expect(screen.getByText(/inspect calibration and component drivers/i)).toBeInTheDocument();
    expect(screen.getByText("United States")).toBeInTheDocument();
    expect(screen.getByText("Lineup snapshot")).toBeInTheDocument();
    expect(screen.getAllByText("run_stage5_latest").length).toBeGreaterThan(0);
    expect(screen.getAllByText("wdl_snapshot_v0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("stage5_chemistry_matchup_v0").length).toBeGreaterThan(0);
    expect(screen.getByText("104 predictions")).toBeInTheDocument();
    expect(screen.getAllByText("cal_20260623_120000").length).toBeGreaterThan(0);
    expect(
      screen.getAllByText("Current tournament slate is uncalibrated while a trained calibration is available.")
        .length
    ).toBeGreaterThan(0);
  });
});
