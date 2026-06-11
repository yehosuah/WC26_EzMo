import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PlayerDetailView } from "@/components/player-detail-view";

const playerPayload = {
  player: {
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
  },
  latest_market_value: 22000000,
  memberships: [
    {
      team: { id: "team_usa", slug: "united_states", name: "United States" },
      valid_from: "2026-01-01",
      valid_to: null,
      as_of_date: "2026-05-25",
      squad_status: "active",
      shirt_number: 11
    }
  ],
  recent_stats: [
    {
      match_id: "match_demo_seed_wc26_004",
      team_id: "team_usa",
      as_of_date: "2026-06-10",
      position: "ST",
      position_group: "ST",
      is_starter: true,
      minutes: 90
    }
  ],
  warnings: [
    {
      severity: "warning",
      code: "market_value_stale",
      message: "Market value is older than the current prediction window."
    }
  ]
};

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("PlayerDetailView", () => {
  it("renders PRD player-detail sections and missing endpoint status panels", async () => {
    vi.spyOn(global, "fetch").mockImplementation((input: RequestInfo | URL) => {
      const url = String(input);
      return Promise.resolve({
        ok: url.endsWith("/api/players/player_usa_st"),
        status: url.endsWith("/api/players/player_usa_st") ? 200 : 404,
        json: async () => playerPayload
      } as Response);
    });

    render(<PlayerDetailView playerId="player_usa_st" />);

    expect(await screen.findByText("United States ST 11")).toBeInTheDocument();
    expect(screen.getAllByText("Overview").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Performance").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Role").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Chemistry").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Match Impact").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Pattern Detection").length).toBeGreaterThan(0);
    expect(screen.getByText("5 starts")).toBeInTheDocument();
    expect(screen.getByText("active")).toBeInTheDocument();
    expect(screen.getByText(/market_value_stale/)).toBeInTheDocument();
    expect(screen.getAllByText("Endpoint unavailable").length).toBeGreaterThan(0);
    expect(screen.getByText("/api/players/player_usa_st/match-impact")).toBeInTheDocument();
    expect(screen.getByText("/api/players/player_usa_st/patterns")).toBeInTheDocument();
  });
});
