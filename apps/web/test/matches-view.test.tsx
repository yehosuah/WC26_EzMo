import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MatchesView } from "@/components/matches-view";

const push = vi.fn();
let currentSearch = "";

vi.mock("next/navigation", () => ({
  usePathname: () => "/matches",
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(currentSearch)
}));

const matchPayload = {
  page: 1,
  page_size: 25,
  total: 1,
  total_pages: 1,
  items: [
    {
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
      }
    }
  ]
};

const matchDetailPayload = {
  ...matchPayload.items[0],
  season: "2026",
  lineup: {
    status: "expected",
    home: {
      team_id: "team_usa",
      status: "expected",
      formation: "4-3-3",
      lineup_certainty: 0.72,
      expected_xi_value: 120000000,
      expected_missing_value: 1,
      position_values: {},
      warnings: [],
      starters: []
    },
    away: {
      team_id: "team_germany",
      status: "expected",
      formation: "4-2-3-1",
      lineup_certainty: 0.68,
      expected_xi_value: 110000000,
      expected_missing_value: 0,
      position_values: {},
      warnings: [],
      starters: []
    },
    features: {
      xi_value_diff: 10000000,
      lineup_certainty_home: 0.72,
      lineup_certainty_away: 0.68
    },
    warnings: [],
    player_impacts: []
  },
  chemistry: {
    status: "available",
    feature_version: "chemistry_v0",
    home: null,
    away: null,
    features: { lineup_chemistry_diff: 0.06 },
    warnings: []
  },
  matchups: {
    status: "available",
    feature_version: "matchup_v0",
    features: { zone_matchup_diff: 0.07 },
    explanations: {},
    warnings: []
  }
};

const predictionPayload = {
  id: "pred_wc26_004",
  match_id: "match_demo_seed_wc26_004",
  prediction_run_id: "run_stage5",
  model_version: "wdl_snapshot_v0",
  feature_version: "stage5_chemistry_matchup_v0",
  calibration_version: "uncalibrated_v0",
  predicted_at: "2026-06-10T12:00:00Z",
  prediction_type: "pre_match",
  p_home: 0.42,
  p_draw: 0.27,
  p_away: 0.31,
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
      impact_draw: 0.03,
      impact_away: -0.01,
      summary: "Elo baseline",
      details: { elo_diff: 12 }
    }
  ]
};

beforeEach(() => {
  currentSearch = "";
  push.mockReset();
  vi.restoreAllMocks();
});

describe("MatchesView", () => {
  it("/matches loads WC26 match rows from the API", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => matchPayload
    } as Response);

    render(<MatchesView />);

    expect(screen.getByText("Loading matches...")).toBeInTheDocument();
    expect(await screen.findByText("United States")).toBeInTheDocument();
    expect(screen.getByText("Germany")).toBeInTheDocument();
    expect(screen.getByText("scheduled")).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining(
        "/api/matches?page=1&page_size=25&sort=kickoff_at&direction=asc&competition=fifa_world_cup"
      ),
      expect.objectContaining({ cache: "no-store" })
    );
  });

  it("sorting and filter controls update the URL", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => matchPayload
    } as Response);

    render(<MatchesView />);
    await screen.findByText("United States");

    fireEvent.change(screen.getByLabelText("Status"), {
      target: { value: "scheduled" }
    });
    expect(push).toHaveBeenLastCalledWith("/matches?status=scheduled&page=1");

    fireEvent.change(screen.getByLabelText("Sort"), {
      target: { value: "home_team" }
    });
    expect(push).toHaveBeenLastCalledWith("/matches?sort=home_team&page=1");
  });

  it("renders empty and error states cleanly", async () => {
    vi.spyOn(global, "fetch").mockResolvedValueOnce({
      ok: true,
      json: async () => ({ ...matchPayload, total: 0, total_pages: 1, items: [] })
    } as Response);

    const { unmount } = render(<MatchesView />);
    expect(await screen.findByText("No matches found")).toBeInTheDocument();
    unmount();

    vi.spyOn(global, "fetch").mockResolvedValueOnce({
      ok: false,
      status: 500,
      json: async () => ({ detail: "Server error" })
    } as Response);

    render(<MatchesView />);
    expect(await screen.findByText("Could not load matches")).toBeInTheDocument();
  });

  it("enriches /model rows with prediction probabilities and feature drivers", async () => {
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      const payload = url.includes("/prediction")
        ? predictionPayload
        : url.includes("/api/matches/match_demo_seed_wc26_004")
          ? matchDetailPayload
          : matchPayload;
      return Promise.resolve({
        ok: true,
        status: 200,
        json: async () => payload
      } as Response);
    });

    render(<MatchesView />);

    expect(await screen.findByText("P(Home)")).toBeInTheDocument();
    expect(await screen.findByText("42%")).toBeInTheDocument();
    expect(screen.getByText("27%")).toBeInTheDocument();
    expect(screen.getByText("31%")).toBeInTheDocument();
    expect(screen.getByText("Home win")).toBeInTheDocument();
    expect(screen.getByText("medium")).toBeInTheDocument();
    expect(screen.getByText("70%")).toBeInTheDocument();
    expect(screen.getByText("wdl_snapshot_v0")).toBeInTheDocument();
    expect(screen.getByText("uncalibrated_v0")).toBeInTheDocument();
    expect(screen.getByText("Elo +12")).toBeInTheDocument();
    expect(screen.getByText("XI +€10.0M")).toBeInTheDocument();
    expect(screen.getByText("Chem +0.06")).toBeInTheDocument();
    expect(screen.getByText("Matchup +0.07")).toBeInTheDocument();
  });
});
