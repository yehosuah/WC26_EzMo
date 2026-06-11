import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CalibrationDashboard } from "@/components/model/CalibrationDashboard";

const calibrationPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  sample_count: 3,
  draw_calibration_error: 0.08,
  classwise_buckets: [
    {
      outcome_class: "H",
      bucket_index: 5,
      label: "50%-60%",
      lower_bound: 0.5,
      upper_bound: 0.6,
      count: 2,
      avg_predicted: 0.54,
      observed_rate: 0.5,
      calibration_error: 0.04
    },
    {
      outcome_class: "D",
      bucket_index: 2,
      label: "20%-30%",
      lower_bound: 0.2,
      upper_bound: 0.3,
      count: 3,
      avg_predicted: 0.25,
      observed_rate: 0,
      calibration_error: 0.25
    },
    {
      outcome_class: "A",
      bucket_index: 3,
      label: "30%-40%",
      lower_bound: 0.3,
      upper_bound: 0.4,
      count: 1,
      avg_predicted: 0.35,
      observed_rate: 1,
      calibration_error: 0.65
    }
  ],
  confidence_buckets: [
    {
      label: "low",
      lower_bound: 0,
      upper_bound: 0.45,
      count: 0,
      accuracy: null,
      avg_confidence: null,
      avg_log_loss: null,
      avg_brier_score: null
    },
    {
      label: "medium",
      lower_bound: 0.45,
      upper_bound: 0.6,
      count: 3,
      accuracy: 0.67,
      avg_confidence: 0.53,
      avg_log_loss: 0.76,
      avg_brier_score: 0.44
    },
    {
      label: "high",
      lower_bound: 0.6,
      upper_bound: 1,
      count: 0,
      accuracy: null,
      avg_confidence: null,
      avg_log_loss: null,
      avg_brier_score: null
    }
  ],
  warnings: [
    {
      severity: "warning",
      code: "draw_calibration_error",
      message: "Draw calibration is outside the target tolerance."
    }
  ]
};

const runsPayload = {
  generated_at: "2026-06-23T12:02:00Z",
  runs: [
    {
      run_id: "run_latest_uncalibrated",
      model_version: "wdl_snapshot_v0",
      feature_version: "stage5_chemistry_matchup_v0",
      calibration_version: "uncalibrated_v0",
      started_at: "2026-06-23T12:01:00Z",
      completed_at: "2026-06-23T12:01:30Z",
      status: "completed",
      predictions_count: 104,
      metadata: {}
    },
    {
      run_id: "run_trained_calibration",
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

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("CalibrationDashboard", () => {
  it("loads home draw and away calibration buckets from the API", async () => {
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      return Promise.resolve({
        ok: true,
        json: async () => (url.includes("/api/model/runs") ? runsPayload : calibrationPayload)
      } as Response);
    });

    render(<CalibrationDashboard />);

    expect(await screen.findByRole("heading", { name: "Calibration" })).toBeInTheDocument();
    expect(screen.getByText("cal_20260623_120000")).toBeInTheDocument();
    expect(screen.getByText("Latest trained calibration")).toBeInTheDocument();
    expect(screen.getByText("Latest run calibration")).toBeInTheDocument();
    expect(screen.getByText("uncalibrated_v0")).toBeInTheDocument();
    expect(screen.getByText("Home win")).toBeInTheDocument();
    expect(screen.getByText("Draw")).toBeInTheDocument();
    expect(screen.getByText("Away win")).toBeInTheDocument();
    expect(screen.getByText("Draw calibration error")).toBeInTheDocument();
    expect(screen.getByText("medium")).toBeInTheDocument();
  });
});
