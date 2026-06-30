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
    best_model_key: "elo_only",
    warnings_count: 1
  },
  model_comparison: [
    {
      model_key: "active_model",
      label: "Active model",
      model_version: "wdl_snapshot_v0",
      calibration_version: "cal_20260623_120000",
      sample_count: 8217,
      metrics: { log_loss: 0.76, brier_score: 0.44, ranked_probability_score: 0.21 }
    },
    {
      model_key: "elo_only",
      label: "Elo baseline",
      model_version: "elo_v0",
      calibration_version: "uncalibrated_v0",
      sample_count: 8217,
      metrics: { log_loss: 0.74, brier_score: 0.43, ranked_probability_score: 0.2 }
    }
  ],
  rolling_metrics: [],
  best_calls: [],
  worst_calls: [],
  warnings: [
    {
      severity: "warning",
      code: "active_underperforms_baseline",
      message: "Active advanced model underperforms Elo baseline on latest log loss and should not be treated as healthy without caveats.",
      metric_name: "log_loss",
      metric_value: 0.76
    }
  ]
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
  prediction_distribution: {
    scheduled_prediction_count: 99,
    average_top_probability: 0.41,
    confidence_counts: {
      low: 62,
      medium: 36,
      high: 1
    },
    duplicate_current_prediction_count: 0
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

const artifactsPayload = {
  generated_at: "2026-06-23T12:06:00Z",
  artifacts: [
    {
      artifact_id: "artifact_blender_promoted",
      model_key: "blender_v2",
      model_version: "blender_v2_20260623_120000",
      artifact_type: "blender_v2_model",
      status: "promoted",
      checksum: "sha256:abc",
      feature_version: "training_dataset_v1",
      package_version: "wc26-api-0.1.0",
      class_order: ["H", "D", "A"],
      required_columns: ["elo_rating_diff"],
      created_at: "2026-06-23T12:00:00Z",
      promoted_at: "2026-06-23T12:02:00Z",
      superseded_at: null,
      metadata: { lightgbm_weight: 0.65 }
    },
    {
      artifact_id: "artifact_poisson_promoted",
      model_key: "poisson_dixon_coles",
      model_version: "blender_v2_20260623_120000",
      artifact_type: "poisson_dixon_coles_model",
      status: "promoted",
      checksum: "sha256:def",
      feature_version: "training_dataset_v1",
      package_version: "wc26-api-0.1.0",
      class_order: ["H", "D", "A"],
      required_columns: [],
      created_at: "2026-06-23T12:00:00Z",
      promoted_at: "2026-06-23T12:02:00Z",
      superseded_at: null,
      metadata: { rho: -0.08 }
    }
  ]
};

const featureImportancePayload = {
  generated_at: "2026-06-23T12:06:00Z",
  features: [
    {
      feature_name: "lightgbm_multiclass",
      feature_group: "model_blend",
      weight: 0.65,
      included_in_active_model: true,
      source: "blender_v2_weight",
      artifact_version: "blender_v2_20260623_120000",
      model_key: "blender_v2",
      feature_version: "training_dataset_v1",
      importance_type: "blend_weight",
      rank: 1,
      raw_value: 0.65,
      normalized_importance: 0.65,
      validation_lift: {
        status: "measured",
        log_loss_lift: 0.024,
        baseline_log_loss: 0.744,
        candidate_log_loss: 0.72,
        sample_count: 8217
      }
    },
    {
      feature_name: "elo_rating_diff",
      feature_group: "rating",
      weight: 0.21,
      included_in_active_model: true,
      source: "lightgbm_gain",
      artifact_version: "blender_v2_20260623_120000",
      model_key: "lightgbm_multiclass",
      feature_version: "training_dataset_v1",
      importance_type: "gain",
      rank: 3,
      raw_value: 42,
      normalized_importance: 0.21,
      validation_lift: {
        status: "measured",
        log_loss_lift: 0.018,
        baseline_log_loss: 0.744,
        candidate_log_loss: 0.726,
        sample_count: 8217
      }
    }
  ],
  warnings: []
};

const driftPayload = {
  generated_at: "2026-06-23T12:06:00Z",
  metrics: [
    {
      metric_name: "prediction_psi:p_home",
      latest_value: 0.23,
      previous_value: null,
      delta: 0.23,
      sample_count: 104
    },
    {
      metric_name: "feature_psi:style_matchup_diff",
      latest_value: 0.31,
      previous_value: null,
      delta: 0.31,
      sample_count: 104
    }
  ],
  warnings: [
    {
      severity: "warning",
      code: "prediction_distribution_drift",
      message: "Prediction probability distribution shifted versus the prior monitoring window.",
      metric_name: "prediction_distribution_drift",
      metric_value: null
    }
  ]
};

const simulationPayload = {
  generated_at: "2026-06-23T12:07:00Z",
  competition: summaryPayload.tournament,
  simulations: 1000,
  assumptions: { knockout_draw_policy: "extra_time_then_penalties" },
  team_paths: [
    {
      team: { id: "team_usa", slug: "united_states", name: "United States" },
      expected_points: 5.42,
      expected_goal_difference: 1.74,
      group_rank: 1,
      advance_group: 0.72,
      finish_rank_distribution: { "1": 0.42, "2": 0.3, "3": 0.2, "4": 0.08 },
      stage_advancement: { group: 0.72, final: 0.14 },
      knockout_path: { final: 0.14 }
    }
  ],
  warnings: []
};

const sourceHealthPayload = {
  generated_at: "2026-06-23T12:08:00Z",
  health_status: "warning",
  summary: {
    total: 3,
    healthy: 2,
    warning: 1,
    stale: 0,
    broken: 0,
    blocking_problem_count: 1,
    caveat_count: 0
  },
  sources: [
    {
      source_key: "fixture_sync",
      source_type: "fixtures",
      status: "healthy",
      last_success_at: "2026-06-23T11:55:00Z",
      last_attempt_at: "2026-06-23T11:55:00Z",
      last_failure_at: null,
      records_seen: 104,
      message: "Normalized fixture/result rows are present."
    },
    {
      source_key: "player_value_sync",
      source_type: "player_values",
      status: "warning",
      last_success_at: null,
      last_attempt_at: "2026-06-23T11:40:00Z",
      last_failure_at: null,
      records_seen: 0,
      message: "Player values have not been refreshed."
    }
  ]
};

const promotionGatesPayload = {
  generated_at: "2026-06-23T12:09:00Z",
  status: "blocked",
  summary: {
    gates_passed: 2,
    gates_warning: 1,
    gates_blocked: 2,
    required_log_loss_lift_pct: 1.5,
    best_model_key: "elo_only"
  },
  gates: [
    {
      code: "baseline_log_loss_lift",
      status: "blocked",
      message: "Active model log loss 0.7600 does not beat Elo-only 0.7400 by the required 1.5%.",
      metric_name: "log_loss",
      metric_value: 0.76,
      threshold: 0.7289,
      decision_impact: "Block promotion and keep predictions caveated or baseline-backed."
    },
    {
      code: "calibration_current",
      status: "warning",
      message: "Current tournament slate is uncalibrated while a trained calibration is available.",
      metric_name: null,
      metric_value: null,
      threshold: null,
      decision_impact: "Block model promotion and prediction publication."
    },
    {
      code: "publication_memo_required",
      status: "passed",
      message: "Publication memo memo_run_stage5_latest recommends publish_with_caveats.",
      decision_impact: "Publication memo gate passed for promotion review."
    },
    {
      code: "audit_pack_required",
      status: "blocked",
      message: "prediction_audit_pack evidence is missing; 1 unresolved critical issue(s) block promotion.",
      decision_impact: "Block every model promotion until audit packs and critical-issue gates exist."
    },
    {
      code: "model_thesis_required",
      status: "passed",
      message: "Model thesis tracker covers all required components with kill criteria and action triggers.",
      decision_impact: "Model thesis gate passed for promotion review."
    }
  ],
  warnings: [
    {
      severity: "critical",
      code: "baseline_log_loss_lift",
      message: "Active model log loss 0.7600 does not beat Elo-only 0.7400 by the required 1.5%.",
      metric_name: "log_loss",
      metric_value: 0.76
    }
  ]
};

const publicationMemoPayload = {
  memo_id: "memo_run_stage5_latest",
  run_id: "run_stage5_latest",
  generated_at: "2026-06-23T12:10:00Z",
  evidence_status: "present",
  recommendation: "publish_with_caveats",
  decision_hinge: "Publish with caveats until baseline gate clears.",
  source_scope: {},
  model_scope: {},
  material_outputs: {},
  open_items: []
};

const auditPackPayload = {
  audit_pack_id: "audit_run_stage5_latest",
  run_id: "run_stage5_latest",
  generated_at: "2026-06-23T12:11:00Z",
  evidence_status: "missing",
  readiness_label: "blocked",
  calculation_integrity: {},
  source_integrity: {},
  decision_readiness: {},
  issues: [
    {
      code: "audit_pack_missing",
      severity: "critical",
      category: "evidence",
      finding: "Audit pack missing.",
      decision_impact: "Block model promotion.",
      status: "open"
    }
  ],
  unresolved_critical_issue_count: 1
};

const thesisTrackerPayload = {
  generated_at: "2026-06-23T12:12:00Z",
  evidence_status: "present",
  summary: {
    required_components: ["elo_baseline", "scoreline_model", "lineup_features", "ensemble"],
    covered_components: ["elo_baseline", "scoreline_model", "lineup_features", "ensemble"],
    missing_components: [],
    kill_criteria_breaches: 0
  },
  components: []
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
        : url.includes("/api/model/promotion-gates")
        ? promotionGatesPayload
        : url.includes("/api/publications/run_stage5_latest/memo")
        ? publicationMemoPayload
        : url.includes("/api/publications/run_stage5_latest/audit-pack")
        ? auditPackPayload
        : url.includes("/api/model/thesis-tracker")
        ? thesisTrackerPayload
        : url.includes("/api/model/performance")
        ? performancePayload
        : url.includes("/api/sources/health")
        ? sourceHealthPayload
        : url.includes("/api/model/artifacts")
        ? artifactsPayload
        : url.includes("/api/model/feature-importance")
        ? featureImportancePayload
        : url.includes("/api/model/drift")
        ? driftPayload
        : url.includes("/api/tournaments/comp_demo_wc26/simulation")
        ? simulationPayload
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
    expect(requestedUrls.some((url) => url.includes("/api/model/artifacts"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/model/feature-importance"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/model/drift"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/model/performance"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/model/promotion-gates"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/publications/run_stage5_latest/memo"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/publications/run_stage5_latest/audit-pack"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/model/thesis-tracker"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/sources/health"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/tournaments/comp_demo_wc26/simulation"))).toBe(true);
    expect(screen.getByText("World Cup 2026 only")).toBeInTheDocument();
    expect(screen.getByText("Current tournament slate")).toBeInTheDocument();
    expect(screen.getByText("95.2%")).toBeInTheDocument();
    expect(screen.getByText("Avg top probability")).toBeInTheDocument();
    expect(screen.getByText("41.0%")).toBeInTheDocument();
    expect(screen.getByText("Confidence mix")).toBeInTheDocument();
    expect(screen.getByText("low 62 / med 36 / high 1")).toBeInTheDocument();
    expect(screen.getByText("Duplicate current rows")).toBeInTheDocument();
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
    expect(await screen.findByText("Artifact Registry")).toBeInTheDocument();
    expect(screen.getByText("Feature Importance")).toBeInTheDocument();
    expect(screen.getByText("Drift Monitor")).toBeInTheDocument();
    expect(screen.getByText("Tournament Simulation")).toBeInTheDocument();
    expect(screen.getAllByText("blender_v2_20260623_120000").length).toBeGreaterThan(0);
    expect(screen.getByText("poisson_dixon_coles")).toBeInTheDocument();
    expect(screen.getByText("elo_rating_diff")).toBeInTheDocument();
    expect(screen.getByText("+2.4pp lift")).toBeInTheDocument();
    expect(screen.getByText("+1.8pp lift")).toBeInTheDocument();
    expect(screen.getByText("prediction_psi:p_home")).toBeInTheDocument();
    expect(screen.getByText("United States")).toBeInTheDocument();
    expect(screen.getByText("72.0%")).toBeInTheDocument();
    expect(screen.getByText("active underperforms baseline")).toBeInTheDocument();
    expect(screen.getByText(/underperforms Elo baseline/i)).toBeInTheDocument();
    expect(screen.getByText("Source Health")).toBeInTheDocument();
    expect(screen.getByText("warning overall")).toBeInTheDocument();
    expect(screen.getByText("fixture_sync")).toBeInTheDocument();
    expect(screen.getByText("player_value_sync")).toBeInTheDocument();
    expect(screen.getByText("2 healthy / 1 warning / 0 stale / 0 broken")).toBeInTheDocument();
    expect(screen.getByText("Promotion Gates")).toBeInTheDocument();
    expect(screen.getByText("2 passed / 1 warning / 2 blocked · best model elo_only")).toBeInTheDocument();
    expect(screen.getByText("Active model underperforms baseline")).toBeInTheDocument();
    expect(screen.getAllByText(/does not beat Elo-only 0.7400/i).length).toBeGreaterThan(0);
    expect(screen.getByText("Publication Evidence")).toBeInTheDocument();
    expect(screen.getByText("Latest publication memo")).toBeInTheDocument();
    expect(screen.getByText("Publish with caveats until baseline gate clears.")).toBeInTheDocument();
    expect(screen.getByText("Prediction audit pack")).toBeInTheDocument();
    expect(screen.getByText("1 unresolved critical issue(s)")).toBeInTheDocument();
    expect(screen.getByText("Model thesis tracker")).toBeInTheDocument();
  });
});
