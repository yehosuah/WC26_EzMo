"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { fetchMatches, type MatchListResponse, type MatchRow } from "@/lib/api";
import { readParam } from "@/lib/query-state";

type TeamSummary = {
  team_id: string;
  slug: string;
  name: string;
  matches: number;
  upcoming: number;
  completed: number;
  competitions: Set<string>;
  next_kickoff_at: string | null;
};

function teamRows(matches: MatchRow[]): TeamSummary[] {
  const rows = new Map<string, TeamSummary>();
  for (const match of matches) {
    for (const team of [match.home_team, match.away_team]) {
      const row =
        rows.get(team.id) ??
        {
          team_id: team.id,
          slug: team.slug,
          name: team.name,
          matches: 0,
          upcoming: 0,
          completed: 0,
          competitions: new Set<string>(),
          next_kickoff_at: null
        };
      row.matches += 1;
      row.competitions.add(match.competition.name);
      if (match.status === "scheduled") {
        row.upcoming += 1;
        if (!row.next_kickoff_at || match.kickoff_at < row.next_kickoff_at) {
          row.next_kickoff_at = match.kickoff_at;
        }
      }
      if (match.status === "final") {
        row.completed += 1;
      }
      rows.set(team.id, row);
    }
  }
  return [...rows.values()].sort(
    (a, b) => b.matches - a.matches || a.name.localeCompare(b.name)
  );
}

function formatDate(value: string | null): string {
  if (!value) {
    return "No upcoming match";
  }
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    year: "numeric"
  }).format(new Date(value));
}

export function TeamsView(): ReactElement {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const rawQueryString = searchParams.toString();
  const [data, setData] = useState<MatchListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    const params = new URLSearchParams();
    params.set("page", "1");
    params.set("page_size", "100");
    params.set("sort", "kickoff_at");
    params.set("direction", "asc");
    params.set("competition", "fifa_world_cup");
    params.set("date_from", "2026-06-01T00:00:00Z");
    params.set("date_to", "2026-08-01T00:00:00Z");
    setLoading(true);
    setError(null);
    fetchMatches(params)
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
  }, []);

  const query = readParam(new URLSearchParams(rawQueryString), "q").toLowerCase();
  const rows = useMemo(() => {
    const allRows = teamRows(data?.items ?? []);
    if (!query) {
      return allRows;
    }
    return allRows.filter((row) => row.name.toLowerCase().includes(query));
  }, [data, query]);

  function updateQuery(value: string): void {
    const next = new URLSearchParams(rawQueryString);
    if (value) {
      next.set("q", value);
    } else {
      next.delete("q");
    }
    const serialized = next.toString();
    router.push(serialized ? `${pathname}?${serialized}` : pathname);
  }

  return (
    <main className="model-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Teams</p>
          <h1>Teams</h1>
        </div>
      </header>

      <section className="filters" aria-label="Team filters">
        <label>
          Search
          <input
            value={readParam(new URLSearchParams(rawQueryString), "q")}
            onChange={(event) => updateQuery(event.target.value)}
            placeholder="Team name"
          />
        </label>
      </section>

      <section className="table-wrap" aria-live="polite">
        {loading ? <div className="state">Loading teams...</div> : null}
        {!loading && error ? (
          <ApiErrorNotice
            title="Could not load teams"
            error={error}
            fallbackEndpoint="/api/matches?page=1&page_size=100&sort=kickoff_at&direction=asc&competition=fifa_world_cup"
          />
        ) : null}
        {!loading && !error && rows.length === 0 ? <div className="state">No teams found</div> : null}
        {!loading && !error && rows.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Team</th>
                <th>Competitions</th>
                <th>Matches</th>
                <th>Upcoming</th>
                <th>Completed</th>
                <th>Next match</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((team) => (
                <tr
                  key={team.team_id}
                  role="button"
                  tabIndex={0}
                  onClick={() => router.push(`/teams/${team.team_id}`)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      router.push(`/teams/${team.team_id}`);
                    }
                  }}
                >
                  <td>{team.name}</td>
                  <td>{[...team.competitions].join(", ")}</td>
                  <td>{team.matches} matches</td>
                  <td>{team.upcoming} upcoming</td>
                  <td>{team.completed} completed</td>
                  <td>{formatDate(team.next_kickoff_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </section>
    </main>
  );
}
