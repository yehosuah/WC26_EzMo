"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { fetchPlayers, type PlayerListResponse, type PlayerRow } from "@/lib/api";

function formatMoney(value: number | null): string {
  if (value === null) {
    return "Missing";
  }
  return `€${(value / 1_000_000).toFixed(1)}M`;
}

function readParam(params: URLSearchParams, key: string, fallback = ""): string {
  return params.get(key) ?? fallback;
}

function withPlayerDefaults(params: URLSearchParams): URLSearchParams {
  const next = new URLSearchParams(params);
  if (!next.has("page")) {
    next.set("page", "1");
  }
  if (!next.has("page_size")) {
    next.set("page_size", "25");
  }
  if (!next.has("competition")) {
    next.set("competition", "fifa_world_cup");
  }
  if (!next.has("date_from")) {
    next.set("date_from", "2026-06-01T00:00:00Z");
  }
  if (!next.has("date_to")) {
    next.set("date_to", "2026-08-01T00:00:00Z");
  }
  return next;
}

function teamLabel(player: PlayerRow): string {
  return player.current_team?.name ?? "Unmapped";
}

export function PlayersView(): ReactElement {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const rawQueryString = searchParams.toString();
  const apiParams = useMemo(
    () => withPlayerDefaults(new URLSearchParams(rawQueryString)),
    [rawQueryString]
  );
  const [data, setData] = useState<PlayerListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setError(null);

    fetchPlayers(apiParams)
      .then((payload) => {
        if (alive) {
          setData(payload);
        }
      })
      .catch((apiError: unknown) => {
        if (alive) {
          setError(apiError);
          setData(null);
        }
      })
      .finally(() => {
        if (alive) {
          setLoading(false);
        }
      });

    return () => {
      alive = false;
    };
  }, [apiParams]);

  function updateQuery(key: string, value: string): void {
    const next = new URLSearchParams(rawQueryString);
    if (value) {
      next.set(key, value);
    } else {
      next.delete(key);
    }
    next.set("page", "1");
    const query = next.toString();
    router.push(query ? `${pathname}?${query}` : pathname);
  }

  function goToPage(page: number): void {
    const next = new URLSearchParams(rawQueryString);
    next.set("page", String(page));
    router.push(`${pathname}?${next.toString()}`);
  }

  const currentPage = Number(readParam(apiParams, "page", "1"));
  const totalPages = data?.total_pages ?? 1;

  return (
    <main className="model-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Players</p>
          <h1>Players</h1>
        </div>
      </header>

      <section className="filters" aria-label="Player filters">
        <label>
          Search
          <input
            value={readParam(new URLSearchParams(rawQueryString), "q")}
            onChange={(event) => updateQuery("q", event.target.value)}
            placeholder="Player name"
          />
        </label>
        <label>
          Team
          <input
            value={readParam(new URLSearchParams(rawQueryString), "team")}
            onChange={(event) => updateQuery("team", event.target.value)}
            placeholder="United States"
          />
        </label>
      </section>

      <section className="table-wrap" aria-live="polite">
        {loading ? <div className="state">Loading players...</div> : null}
        {!loading && error ? (
          <ApiErrorNotice
            title="Could not load players"
            error={error}
            fallbackEndpoint={`/api/players?${apiParams.toString()}`}
          />
        ) : null}
        {!loading && !error && data?.items.length === 0 ? (
          <div className="state">No players found</div>
        ) : null}
        {!loading && !error && data && data.items.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Player</th>
                <th>Team</th>
                <th>Pos</th>
                <th>Country</th>
                <th>Value</th>
                <th>Recent minutes</th>
                <th>Recent starts</th>
              </tr>
            </thead>
            <tbody>
              {data.items.map((player) => (
                <tr
                  key={player.player_id}
                  role="button"
                  tabIndex={0}
                  onClick={() => router.push(`/players/${player.player_id}`)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      router.push(`/players/${player.player_id}`);
                    }
                  }}
                >
                  <td>{player.name}</td>
                  <td>{teamLabel(player)}</td>
                  <td>{player.position_group}</td>
                  <td>{player.country_code ?? "INT"}</td>
                  <td className={player.market_value_missing ? "cell-warning" : ""}>
                    {formatMoney(player.latest_market_value)}
                  </td>
                  <td>{player.recent_minutes}</td>
                  <td>{player.recent_starts}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </section>

      <footer className="pagination">
        <span>
          Page {currentPage} of {totalPages}
          {data ? ` · ${data.total} players` : ""}
        </span>
        <div>
          <button disabled={currentPage <= 1} onClick={() => goToPage(currentPage - 1)}>
            Previous
          </button>
          <button
            disabled={currentPage >= totalPages}
            onClick={() => goToPage(currentPage + 1)}
          >
            Next
          </button>
        </div>
      </footer>
    </main>
  );
}
