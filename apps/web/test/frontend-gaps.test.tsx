import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DataHealthView } from "@/components/data-health-view";
import { ModelRunsView } from "@/components/model/ModelRunsView";
import { OverviewView } from "@/components/overview-view";
import { TeamsView } from "@/components/teams-view";

const push = vi.fn();
let currentSearch = "";

vi.mock("next/navigation", () => ({
  usePathname: () => "/teams",
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(currentSearch)
}));

const matchesPayload = {
  page: 1,
  page_size: 100,
  total: 2,
  total_pages: 1,
  items: [
    {
      match_id: "match_1",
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
      }
    },
    {
      match_id: "match_2",
      kickoff_at: "2026-06-15T19:00:00Z",
      competition: { id: "comp_demo_wc26", slug: "demo_wc26", name: "Demo WC26" },
      stage: "Group Stage",
      round: "Matchday 1",
      home_team: { id: "team_usa", slug: "united_states", name: "United States" },
      away_team: { id: "team_mexico", slug: "mexico", name: "Mexico" },
      status: "final",
      result: { home_score_ft: 2, away_score_ft: 1, target_wdl: "H" },
      neutral_site: {
        is_neutral_site: true,
        venue_type: "host_country_neutral",
        venue_name: "SoFi Stadium",
        venue_city: "Inglewood",
        venue_country_code: "USA"
      }
    }
  ]
};

const tournamentsPayload = {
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
      matches_predicted: 2,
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

const backendDataHealthPayload = {
  generated_at: "2026-06-23T12:01:00Z",
  health_status: "warning",
  summary: {
    fixtures_total: 6,
    scheduled_matches: 3,
    completed_matches: 3,
    predictions_total: 2,
    missing_predictions: 1,
    unscored_predictions: 1,
    unmatched_teams: 0,
    unmatched_players: 2,
    open_issues: 3
  },
  source_statuses: [
    {
      source_key: "fixture_sync",
      source_type: "fixtures",
      status: "healthy",
      last_success_at: "2026-06-23T11:55:00Z",
      last_attempt_at: "2026-06-23T11:55:00Z",
      records_seen: 6,
      message: "Normalized fixture/result rows are present."
    },
    {
      source_key: "player_value_sync",
      source_type: "player_values",
      status: "warning",
      last_success_at: null,
      last_attempt_at: "2026-06-23T11:40:00Z",
      records_seen: 0,
      message: "Player values have not been refreshed."
    }
  ],
  job_statuses: [
    {
      job_key: "prediction_jobs",
      status: "warning",
      last_success_at: "2026-06-23T10:00:00Z",
      last_attempt_at: "2026-06-23T10:00:00Z",
      message: "One or more scheduled matches are missing prediction snapshots."
    },
    {
      job_key: "calibration_jobs",
      status: "healthy",
      last_success_at: "2026-06-23T09:00:00Z",
      last_attempt_at: "2026-06-23T09:00:00Z",
      message: "A calibration run is stored."
    }
  ],
  checks: [
    {
      severity: "warning",
      code: "missing_predictions",
      message: "Scheduled fixtures are missing prediction snapshots.",
      team_id: null,
      player_id: null
    }
  ]
};

const opsReadinessPayload = {
  generated_at: "2026-06-23T12:01:30Z",
  status: "blocked",
  checks: [
    {
      code: "duplicate_current_predictions",
      status: "passed",
      message: "Current predictions are unique per match and type.",
      count: 0,
      cleaned_count: 1
    },
    {
      code: "stale_started_jobs",
      status: "blocked",
      message: "1 queued, started, or retry job(s) are older than the TTL.",
      count: 1
    },
    {
      code: "calibration_mismatch",
      status: "blocked",
      message: "Current tournament slate is uncalibrated while a trained calibration is available."
    },
    {
      code: "source_health",
      status: "passed",
      message: "All readiness-blocking sources are healthy; 2 optional source caveat(s) are visible.",
      count: 0
    }
  ],
  summary: {
    duplicate_current_predictions: 0,
    duplicate_current_predictions_cleaned: 1,
    stale_started_jobs: 1,
    calibration_mismatch: true,
    source_health_problems: 0,
    source_health_caveats: 2,
    source_health_status: "warning"
  }
};

const modelRunsPayload = {
  generated_at: "2026-06-23T12:02:00Z",
  runs: [
    {
      run_id: "run_stage5_latest",
      model_version: "wdl_snapshot_v0",
      feature_version: "stage5_chemistry_matchup_v0",
      calibration_version: "cal_20260623_120000",
      started_at: "2026-06-23T12:01:00Z",
      completed_at: "2026-06-23T12:01:30Z",
      status: "completed",
      predictions_count: 104,
      metadata: {
        completed_matches_used: 8217,
        matches_predicted: 104
      }
    }
  ]
};

const reportsPayload = {
  generated_at: "2026-06-23T12:00:00Z",
  headline: "Model is medium confidence across the next slate.",
  kpis: [
    { label: "Log loss", value: "0.72", status: "ok" },
    { label: "Draw calibration", value: "0.04", status: "watch" }
  ],
  model_comparison: [],
  best_calls: [],
  worst_calls: [],
  warnings: [
    {
      severity: "warning",
      code: "small_sample",
      message: "Tournament sample is still small."
    }
  ]
};

const performancePayload = {
  generated_at: "2026-06-23T12:00:00Z",
  summary: {
    scored_predictions: 3,
    best_model_key: "active",
    warnings_count: 1
  },
  model_comparison: [],
  rolling_metrics: [],
  best_calls: [],
  worst_calls: [],
  warnings: []
};

beforeEach(() => {
  currentSearch = "";
  push.mockReset();
  vi.restoreAllMocks();
});

describe("frontend gap views", () => {
  it("/ renders an executive overview from API-backed model, match, tournament, and report data", async () => {
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      const payload = url.includes("/api/reports")
        ? reportsPayload
        : url.includes("/api/model/performance")
          ? performancePayload
          : url.includes("/api/tournaments")
            ? tournamentsPayload
            : matchesPayload;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => payload
      } as Response);
    });

    render(<OverviewView />);

    expect(await screen.findByText("Executive Overview")).toBeInTheDocument();
    expect(screen.getByText("Upcoming WC26 matches")).toBeInTheDocument();
    expect(screen.getByText("WC26 tournament coverage")).toBeInTheDocument();
    expect(screen.getByText("Data and tournament risk")).toBeInTheDocument();
    expect(screen.getAllByText("Demo WC26").length).toBeGreaterThan(0);
    expect(screen.getByText("United States vs Germany")).toBeInTheDocument();
  });

  it("/teams derives a team directory from API-backed match rows", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => matchesPayload
    } as Response);

    render(<TeamsView />);

    expect(await screen.findByText("United States")).toBeInTheDocument();
    expect(screen.getByText("2 matches")).toBeInTheDocument();
    expect(screen.getAllByText("1 completed").length).toBeGreaterThan(0);
    expect(screen.getAllByText("1 upcoming").length).toBeGreaterThan(0);
    expect(screen.getByText("Germany")).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/matches?page=1&page_size=100"),
      expect.objectContaining({ cache: "no-store" })
    );
  });

  it("/data-health summarizes API health and tournament data-quality coverage", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      requestedUrls.push(url);
      const payload = url.includes("/api/ops/readiness")
        ? opsReadinessPayload
        : url.includes("/api/data-health")
        ? backendDataHealthPayload
        : url.endsWith("/health")
        ? { status: "ok" }
        : url.endsWith("/api/tournaments")
          ? tournamentsPayload
          : dataQualityPayload;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => payload
      } as Response);
    });

    render(<DataHealthView />);

    expect(await screen.findByText("API health")).toBeInTheDocument();
    expect(requestedUrls.some((url) => url.includes("/api/data-health"))).toBe(true);
    expect(requestedUrls.some((url) => url.includes("/api/ops/readiness"))).toBe(true);
    expect(screen.getByText("ok")).toBeInTheDocument();
    expect(screen.getByText("Demo WC26")).toBeInTheDocument();
    expect(screen.getByText("Fixture coverage")).toBeInTheDocument();
    expect(screen.getByText("missing_scored_predictions")).toBeInTheDocument();
    expect(screen.getByText("Backend Data Health")).toBeInTheDocument();
    expect(screen.getByText("Provider & source health")).toBeInTheDocument();
    expect(screen.getByText("Job health")).toBeInTheDocument();
    expect(screen.getByText("fixture_sync")).toBeInTheDocument();
    expect(screen.getByText("player_value_sync")).toBeInTheDocument();
    expect(screen.getByText("prediction_jobs")).toBeInTheDocument();
    expect(screen.getByText("calibration_jobs")).toBeInTheDocument();
    expect(screen.getByText("Scheduled fixtures are missing prediction snapshots.")).toBeInTheDocument();
    expect(screen.getByText("Ops Readiness")).toBeInTheDocument();
    expect(screen.getByText("Blocking source failures")).toBeInTheDocument();
    expect(screen.getByText("Optional source caveats")).toBeInTheDocument();
    expect(screen.getByText("All readiness-blocking sources are healthy; 2 optional source caveat(s) are visible.")).toBeInTheDocument();
  });

  it("/data-health can focus on a failed endpoint from an error breadcrumb", async () => {
    currentSearch = "endpoint=%2Fapi%2Fplayers%3Fpage%3D1%26page_size%3D25";
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/health")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => ({ status: "ok" })
        } as Response);
      }
      if (url.includes("/api/data-health")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => backendDataHealthPayload
        } as Response);
      }
      if (url.includes("/api/ops/readiness")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => opsReadinessPayload
        } as Response);
      }
      if (url.endsWith("/api/tournaments")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => tournamentsPayload
        } as Response);
      }
      if (url.includes("/api/tournaments/comp_demo_wc26/data-quality")) {
        return Promise.resolve({
          ok: true,
          status: 200,
          json: async () => dataQualityPayload
        } as Response);
      }
      return Promise.resolve({
        ok: false,
        status: 500,
        statusText: "Internal Server Error",
        json: async () => ({ detail: "database connection failed" })
      } as Response);
    });

    render(<DataHealthView />);

    expect(await screen.findByText("Focused endpoint")).toBeInTheDocument();
    expect(screen.getByText("/api/players?page=1&page_size=25")).toBeInTheDocument();
    expect(screen.getByText("HTTP 500")).toBeInTheDocument();
    expect(screen.getByText("Endpoint unavailable")).toBeInTheDocument();
  });

  it("/model/runs renders real model run history from the backend", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => modelRunsPayload
    } as Response);

    render(<ModelRunsView />);

    expect(await screen.findByText("Model Runs")).toBeInTheDocument();
    expect(screen.getAllByText("run_stage5_latest").length).toBeGreaterThan(0);
    expect(screen.getAllByText("wdl_snapshot_v0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("cal_20260623_120000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("104").length).toBeGreaterThan(0);
    expect(screen.queryByText(/still needs to be implemented/i)).not.toBeInTheDocument();
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledWith(
        expect.stringContaining("/api/model/runs"),
        expect.objectContaining({ cache: "no-store" })
      );
    });
  });
});
