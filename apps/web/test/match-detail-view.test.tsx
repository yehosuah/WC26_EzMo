import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MatchDetailView } from "@/components/match-detail-view";

const matchPayload = {
  match_id: "match_demo_seed_wc26_004",
  kickoff_at: "2026-06-20T19:00:00Z",
  competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
  stage: "Group Stage",
  round: "Matchday 2",
  home_team: { id: "team_usa", slug: "united_states", name: "United States" },
  away_team: { id: "team_germany", slug: "germany", name: "Germany" },
  status: "scheduled",
  result: { home_score_ft: null, away_score_ft: null, target_wdl: null },
  neutral_site: {
    is_neutral_site: true,
    venue_type: "host_country_neutral",
    venue_name: "AT&T Stadium",
    venue_city: "Arlington",
    venue_country_code: "USA"
  },
  season: "2026",
  chemistry: {
    status: "available",
    feature_version: "chemistry_v0",
    features: {
      lineup_chemistry_home: 0.64,
      lineup_chemistry_away: 0.58,
      lineup_chemistry_diff: 0.06,
      defensive_chemistry_diff: 0.04,
      midfield_chemistry_diff: 0.02,
      attacking_chemistry_diff: 0.08,
      left_side_chemistry_diff: 0.03,
      right_side_chemistry_diff: -0.01,
      central_spine_continuity_diff: 0.07,
      formation_stability_diff: 0.1
    },
    home: null,
    away: null,
    warnings: []
  },
  matchups: {
    status: "available",
    feature_version: "matchup_v0",
    features: {
      left_side_matchup: 0.15,
      right_side_matchup: -0.04,
      central_matchup: 0.11,
      aerial_matchup: 0.05,
      set_piece_matchup: 0.03,
      transition_matchup: 0.09,
      zone_matchup_diff: 0.07,
      style_matchup_diff: 0.06,
      chemistry_matchup_diff: 0.04,
      attack_vs_defense_value_diff: 0.13,
      midfield_control_diff: 0.08,
      gk_shot_stopping_diff: -0.02
    },
    explanations: {
      home_perspective: { left_attack_vs_right_defense: 0.2 },
      away_perspective: { right_attack_vs_left_defense: 0.05 }
    },
    warnings: [
      {
        severity: "warning",
        code: "missing_style_matchup_data",
        message: "Style-specific matchup inputs are missing.",
        team_id: null,
        player_id: null
      }
    ]
  },
  lineup: {
    status: "expected",
    features: {
      expected_xi_value_home: 120000000,
      expected_xi_value_away: 110000000,
      xi_value_diff: 10000000,
      attack_value_vs_defense_diff: 8500000,
      midfield_value_diff: 3000000,
      gk_value_diff: -1500000,
      expected_missing_value_home: 1,
      expected_missing_value_away: 0,
      lineup_certainty_home: 0.72,
      lineup_certainty_away: 0.68,
      lineup_certainty_diff: 0.04
    },
    warnings: [
      {
        severity: "warning",
        code: "missing_player_values",
        message: "1 expected starter is missing market value data.",
        team_id: "team_usa",
        player_id: null
      },
      {
        severity: "warning",
        code: "rejected_future_confirmed_lineup",
        message: "Confirmed lineup was rejected because it was published after prediction time.",
        team_id: "team_usa",
        player_id: null
      }
    ],
    player_impacts: [
      {
        player_id: "player_usa_st",
        player_name: "United States ST 11",
        team_id: "team_usa",
        side: "home",
        position_group: "ST",
        market_value: 22000000,
        market_value_currency: "EUR",
        start_score: 0.82,
        xi_value_share: 0.18,
        impact_label: "XI value contribution"
      }
    ],
    home: {
      team_id: "team_usa",
      status: "expected",
      formation: "4-3-3",
      lineup_certainty: 0.72,
      expected_xi_value: 120000000,
      expected_missing_value: 1,
      position_values: { attack: 48000000, midfield: 36000000, defense: 28000000, gk: 8000000 },
      warnings: [],
      starters: [
        {
          player_id: "player_usa_st",
          player_name: "United States ST 11",
          team_id: "team_usa",
          primary_position: "ST",
          position_group: "ST",
          assigned_position: "ST",
          start_score: 0.82,
          started_last_match: 1,
          starts_last_5: 1,
          minutes_last_5: 90,
          season_minutes_share: 1,
          recent_minutes_missing: false,
          market_value: 22000000,
          market_value_currency: "EUR",
          market_value_as_of: "2026-05-25T00:00:00+00:00",
          market_value_missing: false
        }
      ]
    },
    away: {
      team_id: "team_germany",
      status: "expected",
      formation: "4-2-3-1",
      lineup_certainty: 0.68,
      expected_xi_value: 110000000,
      expected_missing_value: 0,
      position_values: { attack: 42000000, midfield: 37000000, defense: 23000000, gk: 8000000 },
      warnings: [],
      starters: []
    }
  }
};

const predictionPayload = {
  id: "pred_match_demo_seed_wc26_004_001",
  match_id: "match_demo_seed_wc26_004",
  prediction_run_id: "run_stage2_001",
  model_version: "wdl_snapshot_v0",
  feature_version: "stage2_basic_team_history_v0",
  calibration_version: "uncalibrated_v0",
  predicted_at: "2026-06-10T12:00:00Z",
  prediction_type: "pre_match",
  raw_p_home: 0.42,
  raw_p_draw: 0.29,
  raw_p_away: 0.29,
  p_home: 0.42,
  p_draw: 0.29,
  p_away: 0.29,
  predicted_class: "H",
  confidence: "medium",
  entropy: 1.08,
  is_calibrated: false,
  status: "current",
  components: [
    {
      id: "component_elo",
      component_name: "elo",
      p_home: 0.4,
      p_draw: 0.3,
      p_away: 0.3,
      weight: 0.45,
      impact_home: -0.02,
      impact_draw: 0.01,
      impact_away: 0.01,
      summary: "Elo baseline rates United States and Germany close together.",
      details: {
        elo_diff: 0,
        probability_delta: { p_home: -0.02, p_draw: 0.01, p_away: 0.01 },
        impact_reference: "uninformative_prior",
        validated_lift: { status: "measured", log_loss_lift: 0.012 }
      }
    },
    {
      id: "component_poisson",
      component_name: "poisson_score_model",
      p_home: 0.44,
      p_draw: 0.28,
      p_away: 0.28,
      weight: 0.55,
      impact_home: 0.02,
      impact_draw: -0.01,
      impact_away: -0.01,
      summary: "Poisson score model gives United States a narrow edge.",
      details: {
        lambda_home: 1.3,
        lambda_away: 1.1,
        probability_delta: { p_home: 0.02, p_draw: -0.01, p_away: -0.01 },
        impact_reference: "elo",
        validated_lift: { status: "measured", log_loss_lift: 0.018 }
      }
    },
    {
      id: "component_chemistry",
      component_name: "chemistry",
      p_home: 0.42,
      p_draw: 0.29,
      p_away: 0.29,
      weight: 0,
      impact_home: 0,
      impact_draw: 0,
      impact_away: 0,
      summary: "Chemistry layer favors the home side by 0.06; not included in the blend.",
      details: {
        included_in_blender: false,
        training_feature_group: "chemistry",
        probability_delta: { p_home: 0, p_draw: 0, p_away: 0 },
        impact_reference: "blend",
        validated_lift: { status: "pending_walk_forward" }
      }
    },
    {
      id: "component_matchup",
      component_name: "matchup",
      p_home: 0.42,
      p_draw: 0.29,
      p_away: 0.29,
      weight: 0,
      impact_home: 0,
      impact_draw: 0,
      impact_away: 0,
      summary: "Opponent-specific matchup layer favors the home side by 0.07; not included in the blend.",
      details: {
        included_in_blender: false,
        training_feature_group: "matchup",
        probability_delta: { p_home: 0, p_draw: 0, p_away: 0 },
        impact_reference: "chemistry",
        validated_lift: { status: "pending_walk_forward" }
      }
    }
  ],
  publication_readiness: "publish_with_caveats",
  warnings: [
    {
      severity: "warning",
      code: "lineup_snapshot_missing",
      message: "Prediction can publish, but lineup inputs are not confirmed.",
      team_id: null,
      player_id: null
    }
  ],
  why_uncertain: [
    "Lineup certainty is below the publication threshold."
  ],
  what_would_change_this: [
    "Confirmed lineups or fresh player availability would move the forecast."
  ]
};

const predictionHistoryPayload = {
  match_id: "match_demo_seed_wc26_004",
  snapshots: [
    {
      prediction_id: "pred_match_demo_seed_wc26_004_002",
      prediction_run_id: "run_stage2_002",
      predicted_at: "2026-06-11T12:00:00Z",
      model_version: "wdl_snapshot_v0",
      feature_version: "stage2_basic_team_history_v0",
      calibration_version: "uncalibrated_v0",
      probabilities: { p_home: 0.42, p_draw: 0.29, p_away: 0.29 },
      predicted_class: "H",
      confidence: "medium",
      status: "current"
    },
    {
      prediction_id: "pred_match_demo_seed_wc26_004_001",
      prediction_run_id: "run_stage2_001",
      predicted_at: "2026-06-10T12:00:00Z",
      model_version: "wdl_snapshot_v0",
      feature_version: "stage2_basic_team_history_v0",
      calibration_version: "uncalibrated_v0",
      probabilities: { p_home: 0.34, p_draw: 0.31, p_away: 0.35 },
      predicted_class: "A",
      confidence: "medium",
      status: "locked"
    }
  ],
  movement: {
    previous_prediction_id: "pred_match_demo_seed_wc26_004_001",
    current_prediction_id: "pred_match_demo_seed_wc26_004_002",
    delta_home: 0.08,
    delta_draw: -0.02,
    delta_away: -0.06,
    largest_delta_class: "H",
    changed_predicted_class: true,
    review_label: "Prediction moved",
    review_reason: "Home probability moved up 8.0% since the previous snapshot.",
    drivers: [
      "Predicted class changed from A to H.",
      "Largest probability movement is home (+8.0%)."
    ]
  }
};

function mockFetchWithPrediction(status = 200): void {
  vi.spyOn(global, "fetch").mockImplementation((input: string | URL | Request) => {
    const url = String(input);
    if (url.includes("/prediction-history")) {
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => predictionHistoryPayload
      } as Response);
    }
    if (url.includes("/prediction")) {
      return Promise.resolve({
        ok: status >= 200 && status < 300,
        status,
        json: async () => predictionPayload
      } as Response);
    }
    return Promise.resolve({
      ok: true,
      status: 200,
      json: async () => matchPayload
    } as Response);
  });
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("MatchDetailView", () => {
  it("renders API-backed probability summary and prediction components", async () => {
    mockFetchWithPrediction();

    render(<MatchDetailView matchId="match_demo_seed_wc26_004" />);

    expect(await screen.findByText("United States vs Germany")).toBeInTheDocument();
    expect(screen.getByText("42%")).toBeInTheDocument();
    expect(screen.getAllByText("29%")).toHaveLength(2);
    expect(screen.getByText("Predicted result")).toBeInTheDocument();
    expect(screen.getAllByText("Home win").length).toBeGreaterThan(0);
    expect(screen.getAllByText("wdl_snapshot_v0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("uncalibrated_v0").length).toBeGreaterThan(0);
    expect(screen.getByText("Prediction Readiness")).toBeInTheDocument();
    expect(screen.getByText("publish with caveats")).toBeInTheDocument();
    expect(screen.getByText(/lineup_snapshot_missing/)).toBeInTheDocument();
    expect(screen.getByText("Prediction can publish, but lineup inputs are not confirmed.")).toBeInTheDocument();
    expect(screen.getByText("Why uncertain")).toBeInTheDocument();
    expect(screen.getByText("Lineup certainty is below the publication threshold.")).toBeInTheDocument();
    expect(screen.getByText("What would change this")).toBeInTheDocument();
    expect(screen.getByText("Confirmed lineups or fresh player availability would move the forecast.")).toBeInTheDocument();
    expect(screen.getByText("Elo baseline")).toBeInTheDocument();
    expect(screen.getByText("Poisson score model")).toBeInTheDocument();
    expect(screen.getByText("Chemistry")).toBeInTheDocument();
    expect(screen.getByText("Face-to-face matchup")).toBeInTheDocument();
    expect(screen.getByText("Weight 45%")).toBeInTheDocument();
    expect(screen.getByText("Impact H -2.0pp / D +1.0pp / A +1.0pp")).toBeInTheDocument();
    expect(screen.getByText("Validated lift +1.8pp log loss")).toBeInTheDocument();
    expect(screen.getAllByText("Validated lift pending").length).toBeGreaterThan(0);
    expect(screen.getByText("Raw vs Calibrated")).toBeInTheDocument();
    expect(screen.getByText("Probability Movement")).toBeInTheDocument();
    expect(screen.getByText("Prediction moved")).toBeInTheDocument();
    expect(screen.getByText("Home probability moved up 8.0% since the previous snapshot.")).toBeInTheDocument();
    expect(screen.getByText("Predicted class changed from A to H.")).toBeInTheDocument();
    expect(screen.getByText("Tournament Context")).toBeInTheDocument();
    expect(screen.getByText("Model Audit")).toBeInTheDocument();
    expect(screen.getByText("run_stage2_001")).toBeInTheDocument();
    expect(screen.getByText("stage2_basic_team_history_v0")).toBeInTheDocument();
    expect(screen.getByText("Post-match Review")).toBeInTheDocument();
    expect(screen.getByText("Pending kickoff")).toBeInTheDocument();
    expect(screen.getByText("Lineups")).toBeInTheDocument();
    expect(screen.getAllByText("expected").length).toBeGreaterThan(0);
    expect(screen.getByText("XI value diff")).toBeInTheDocument();
    expect(screen.getByText("€10.0M")).toBeInTheDocument();
    expect(screen.getByText(/missing_player_values/)).toBeInTheDocument();
    expect(screen.getAllByText("United States ST 11").length).toBeGreaterThan(0);
    expect(screen.getByText("XI value contribution")).toBeInTheDocument();
    expect(screen.getByText("Chemistry + Matchup")).toBeInTheDocument();
    expect(screen.getByText("Overall chemistry diff")).toBeInTheDocument();
    expect(screen.getByText("Central spine continuity")).toBeInTheDocument();
    expect(screen.getByText("Left-side matchup")).toBeInTheDocument();
    expect(screen.getByText("Set-piece matchup")).toBeInTheDocument();
    expect(screen.getByText(/missing_style_matchup_data/)).toBeInTheDocument();
  });

  it("keeps match detail visible when a prediction snapshot is unavailable", async () => {
    mockFetchWithPrediction(404);

    render(<MatchDetailView matchId="match_demo_seed_wc26_004" />);

    expect(await screen.findByText("United States vs Germany")).toBeInTheDocument();
    expect(screen.getByText("Prediction unavailable")).toBeInTheDocument();
  });
});
