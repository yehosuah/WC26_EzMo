import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TournamentDetail } from "@/components/tournaments/TournamentDetail";
import { TournamentsOverview } from "@/components/tournaments/TournamentsOverview";

const push = vi.fn();

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push })
}));

const tournamentListPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  tournaments: [
    {
      competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
      season: "2026",
      competition_type: "international",
      team_type: "national",
      current_stage: "Group Stage",
      next_kickoff_at: "2026-06-20T19:00:00Z",
      matches_total: 6,
      upcoming_matches: 3,
      completed_matches: 3,
      matches_predicted: 3,
      data_health_status: "warning",
      warnings: [
        {
          severity: "warning",
          code: "small_sample",
          message: "Tournament sample is still small."
        }
      ]
    }
  ]
};

const detailPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  summary: tournamentListPayload.tournaments[0]
};

const stagePayload = {
  generated_at: "2026-06-23T12:00:00Z",
  competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
  current_stage: "Group Stage",
  current_round: "Matchday 2",
  stage_type: "group",
  rounds: [
    { stage: "Group Stage", round: "Matchday 1", scheduled: 3, completed: 3, predicted: 0 },
    { stage: "Group Stage", round: "Matchday 2", scheduled: 3, completed: 0, predicted: 3 }
  ],
  pressure_context: [
    {
      severity: "info",
      code: "neutral_site_context",
      message: "Neutral-site labels are shown as context, not normal home advantage."
    }
  ]
};

const matchesPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
  matches: [
    {
      match_id: "match_demo_seed_wc26_004",
      kickoff_at: "2026-06-20T19:00:00Z",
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
      prediction: {
        prediction_id: "pred_wc26_004",
        prediction_run_id: "run_stage5",
        model_version: "wdl_snapshot_v0",
        feature_version: "stage5_chemistry_matchup_v0",
        calibration_version: "uncalibrated_v0",
        predicted_at: "2026-06-10T12:00:00Z",
        probabilities: { p_home: 0.42, p_draw: 0.27, p_away: 0.31 },
        predicted_class: "H",
        confidence: "medium",
        status: "current",
        log_loss: null,
        brier_score: null
      },
      importance: "Group Stage / Matchday 2",
      lineup_certainty: 0.81,
      data_warnings: []
    }
  ]
};

const standingsPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
  stage_type: "group",
  standings: [
    {
      rank: 1,
      team: { id: "team_usa", slug: "united_states", name: "United States" },
      played: 1,
      won: 1,
      drawn: 0,
      lost: 0,
      goals_for: 2,
      goals_against: 1,
      goal_difference: 1,
      points: 3,
      form: ["W"]
    }
  ],
  bracket_rounds: [],
  warnings: []
};

const modelSummaryPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
  matches_predicted: 3,
  upcoming_matches: 3,
  completed_matches: 3,
  log_loss: 0.72,
  multiclass_brier: 0.44,
  draw_calibration_error: 0.04,
  home_calibration_error: 0.03,
  away_calibration_error: 0.05,
  average_confidence: 0.48,
  average_goals: 2.33,
  draw_rate: 0.33,
  upset_rate: 0.33,
  data_completeness: 0.83,
  model_versions: ["wdl_snapshot_v0"],
  feature_versions: ["stage5_chemistry_matchup_v0"],
  calibration_versions: ["uncalibrated_v0"],
  calibration: [
    {
      outcome_class: "H",
      average_predicted: 0.42,
      observed_rate: 0.33,
      calibration_error: 0.09,
      sample_count: 3
    },
    {
      outcome_class: "D",
      average_predicted: 0.27,
      observed_rate: 0.33,
      calibration_error: 0.06,
      sample_count: 3
    },
    {
      outcome_class: "A",
      average_predicted: 0.31,
      observed_rate: 0.33,
      calibration_error: 0.02,
      sample_count: 3
    }
  ],
  best_predictions: [],
  worst_predictions: [],
  warnings: []
};

const dataQualityPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
  health_status: "warning",
  fixture_coverage: 1,
  result_coverage: 0.5,
  prediction_coverage: 0.5,
  scored_prediction_coverage: 0,
  lineup_snapshot_coverage: 0.5,
  feature_snapshot_coverage: 0.5,
  data_completeness: 0.57,
  warnings: [
    {
      severity: "warning",
      code: "missing_scored_predictions",
      message: "No scored tournament prediction snapshots are available yet."
    }
  ]
};

function mockTournamentFetches(): void {
  vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
    const url = String(input);
    const payload =
      url.endsWith("/api/tournaments")
        ? tournamentListPayload
        : url.endsWith("/api/tournaments/comp_demo_wc26")
          ? detailPayload
          : url.endsWith("/stage")
            ? stagePayload
            : url.endsWith("/matches")
              ? matchesPayload
              : url.endsWith("/standings")
                ? standingsPayload
                : url.endsWith("/model-summary")
                  ? modelSummaryPayload
                  : dataQualityPayload;
    return Promise.resolve({
      ok: true,
      json: async () => payload
    } as Response);
  });
}

beforeEach(() => {
  push.mockReset();
  vi.restoreAllMocks();
});

describe("Tournament routes", () => {
  it("/tournaments renders API-backed tournament summaries", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => tournamentListPayload
    } as Response);

    render(<TournamentsOverview />);

    expect(await screen.findByText("Demo WC26")).toBeInTheDocument();
    expect(screen.getByText("3 upcoming")).toBeInTheDocument();
    expect(screen.getByText("3 predicted")).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/tournaments"),
      expect.objectContaining({ cache: "no-store" })
    );
  });

  it("/tournaments/[competitionId] renders tabs with API-backed tournament data", async () => {
    mockTournamentFetches();

    render(<TournamentDetail competitionId="comp_demo_wc26" />);

    expect((await screen.findAllByText("Group Stage")).length).toBeGreaterThan(0);
    expect(screen.getByText("Neutral-site labels are shown as context, not normal home advantage.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Matches" }));
    expect(screen.getByText("p_home 42%")).toBeInTheDocument();
    expect(screen.getByText("p_draw 27%")).toBeInTheDocument();
    expect(screen.getByText("p_away 31%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Model Summary" }));
    expect(screen.getByText("Log loss")).toBeInTheDocument();
    expect(screen.getByText("wdl_snapshot_v0")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Data Quality" }));
    expect(screen.getByText("missing_scored_predictions")).toBeInTheDocument();

    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/tournaments/comp_demo_wc26/model-summary"),
        expect.objectContaining({ cache: "no-store" })
      );
    });
  });

  it("can open tournament detail directly on the Matches or Teams tab", async () => {
    mockTournamentFetches();

    const { rerender } = render(
      <TournamentDetail competitionId="comp_demo_wc26" initialTab="Matches" />
    );

    expect(await screen.findByText("p_home 42%")).toBeInTheDocument();

    rerender(<TournamentDetail competitionId="comp_demo_wc26" initialTab="Teams" />);

    expect(await screen.findByText("United States")).toBeInTheDocument();
    expect(screen.getByText("3 points")).toBeInTheDocument();
  });
});
