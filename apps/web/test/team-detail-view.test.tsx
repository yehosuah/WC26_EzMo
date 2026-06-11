import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TeamDetailView } from "@/components/team-detail-view";

const chemistryPayload = {
  team: { id: "team_usa", slug: "united_states", name: "United States" },
  feature_version: "chemistry_v0",
  prediction_time_utc: "2026-06-10T12:00:00Z",
  summary: {
    lineup_chemistry: 0.66,
    defensive_chemistry: 0.61,
    midfield_chemistry: 0.64,
    attacking_chemistry: 0.7,
    left_side_chemistry: 0.68,
    right_side_chemistry: 0.6,
    central_spine_continuity: 0.72,
    formation_stability: 0.55,
    certainty: 0.42
  },
  pair_links: [
    {
      player_ids: ["player_usa_fb", "player_usa_w"],
      edge: ["FB", "Winger"],
      score: 0.78,
      certainty: 0.5,
      minutes_together: 450,
      co_starts: 5,
      shared_matches: 5,
      side: "left"
    },
    {
      player_ids: ["player_usa_am", "player_usa_st"],
      edge: ["AM", "ST"],
      score: 0.51,
      certainty: 0.1,
      minutes_together: 20,
      co_starts: 0,
      shared_matches: 1,
      side: "central"
    }
  ],
  warnings: [
    {
      severity: "warning",
      code: "weak_chemistry_history",
      message: "Chemistry history is weak.",
      team_id: "team_usa",
      player_id: null
    }
  ]
};

const squadPayload = {
  team: { id: "team_usa", slug: "united_states", name: "United States" },
  players: [
    {
      player_id: "player_usa_st",
      name: "United States ST 11",
      primary_position: "ST",
      position_group: "ST",
      country_code: "USA",
      current_team: { id: "team_usa", slug: "united_states", name: "United States" },
      latest_market_value: 22000000,
      market_value_currency: "EUR",
      market_value_as_of: "2026-05-25T00:00:00+00:00",
      market_value_missing: false,
      recent_minutes: 450,
      recent_starts: 5
    }
  ],
  warnings: []
};

const matchesPayload = {
  page: 1,
  page_size: 10,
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

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("TeamDetailView", () => {
  it("renders the chemistry tab from the team chemistry API", async () => {
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      const payload = url.includes("/squad")
        ? squadPayload
        : url.includes("/matches")
          ? matchesPayload
          : chemistryPayload;
      return Promise.resolve({
        ok: !url.includes("/model-results"),
        status: url.includes("/model-results") ? 404 : 200,
        json: async () => payload
      } as Response);
    });

    render(<TeamDetailView teamId="team_usa" />);

    expect(await screen.findByText("United States")).toBeInTheDocument();
    expect(screen.getAllByText("Overview").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Squad").length).toBeGreaterThan(0);
    expect(screen.getByText("Match Context")).toBeInTheDocument();
    expect(screen.getAllByText("Model Results").length).toBeGreaterThan(0);
    expect(screen.getAllByText("1 player").length).toBeGreaterThan(0);
    expect(screen.getByText("United States ST 11")).toBeInTheDocument();
    expect(screen.getByText("Germany")).toBeInTheDocument();
    expect(screen.getByText("/api/teams/team_usa/model-results")).toBeInTheDocument();
    expect(screen.getByText("Endpoint unavailable")).toBeInTheDocument();
    expect(screen.getAllByText("Chemistry").length).toBeGreaterThan(0);
    expect(screen.getByText("Central spine")).toBeInTheDocument();
    expect(screen.getByText("Left-side chemistry")).toBeInTheDocument();
    expect(screen.getByText("Right-side chemistry")).toBeInTheDocument();
    expect(screen.getByText("Best links")).toBeInTheDocument();
    expect(screen.getByText("Weakest links")).toBeInTheDocument();
    expect(screen.getAllByText(/FB-Winger/).length).toBeGreaterThan(0);
    expect(screen.getByText(/weak_chemistry_history/)).toBeInTheDocument();
  });
});
