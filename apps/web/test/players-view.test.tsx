import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { PlayersView } from "@/components/players-view";

const push = vi.fn();
let currentSearch = "";

vi.mock("next/navigation", () => ({
  usePathname: () => "/players",
  useRouter: () => ({ push }),
  useSearchParams: () => new URLSearchParams(currentSearch)
}));

const playersPayload = {
  page: 1,
  page_size: 25,
  total: 1,
  total_pages: 1,
  items: [
    {
      player_id: "player_usa_st",
      name: "United States ST 11",
      primary_position: "ST",
      position_group: "ST",
      country_code: "USA",
      current_team: { id: "team_usa", slug: "united_states", name: "United States" },
      latest_market_value: 22000000,
      market_value_currency: "EUR",
      market_value_as_of: "2026-05-25T00:00:00Z",
      market_value_missing: false,
      recent_minutes: 90,
      recent_starts: 1
    }
  ]
};

beforeEach(() => {
  currentSearch = "";
  push.mockReset();
  vi.restoreAllMocks();
});

describe("PlayersView", () => {
  it("/players loads player rows from the API", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => playersPayload
    } as Response);

    render(<PlayersView />);

    expect(screen.getByText("Loading players...")).toBeInTheDocument();
    expect(await screen.findByText("United States ST 11")).toBeInTheDocument();
    expect(screen.getByText("United States")).toBeInTheDocument();
    expect(screen.getByText("€22.0M")).toBeInTheDocument();
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining("/api/players?page=1&page_size=25"),
      expect.objectContaining({ cache: "no-store" })
    );
  });

  it("filters players and opens detail rows", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: true,
      json: async () => playersPayload
    } as Response);

    render(<PlayersView />);
    await screen.findByText("United States ST 11");

    fireEvent.change(screen.getByLabelText("Search"), {
      target: { value: "striker" }
    });
    expect(push).toHaveBeenLastCalledWith("/players?q=striker&page=1");

    fireEvent.click(screen.getByText("United States ST 11"));
    expect(push).toHaveBeenLastCalledWith("/players/player_usa_st");
  });

  it("links API failures to Data Health with endpoint details", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue({
      ok: false,
      status: 500,
      statusText: "Internal Server Error",
      json: async () => ({ detail: "database connection failed" })
    } as Response);

    render(<PlayersView />);

    expect(await screen.findByText("Could not load players")).toBeInTheDocument();
    expect(screen.getByText("HTTP 500")).toBeInTheDocument();
    expect(screen.getByText("/api/players?page=1&page_size=25")).toBeInTheDocument();
    expect(screen.getByText("database connection failed")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Data Health" })).toHaveAttribute(
      "href",
      "/data-health?endpoint=%2Fapi%2Fplayers%3Fpage%3D1%26page_size%3D25"
    );
  });
});
