"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import {
  fetchMatches,
  fetchTournaments,
  type MatchListResponse,
  type TournamentListResponse
} from "@/lib/api";

type OverviewData = {
  matches: MatchListResponse | null;
  tournaments: TournamentListResponse | null;
};

async function optional<T>(promise: Promise<T>): Promise<T | null> {
  try {
    return await promise;
  } catch {
    return null;
  }
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

export function OverviewView(): ReactElement {
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let alive = true;
    const matchParams = new URLSearchParams({
      page: "1",
      page_size: "8",
      sort: "kickoff_at",
      direction: "asc",
      competition: "fifa_world_cup",
      date_from: "2026-06-01T00:00:00Z",
      date_to: "2026-08-01T00:00:00Z"
    });

    Promise.all([
      optional(fetchMatches(matchParams)),
      optional(fetchTournaments())
    ]).then(([matches, tournaments]) => {
      if (alive) {
        setData({ matches, tournaments });
        setLoading(false);
      }
    });

    return () => {
      alive = false;
    };
  }, []);

  const upcomingMatches = useMemo(
    () => (data?.matches?.items ?? []).filter((match) => match.status !== "final").slice(0, 4),
    [data]
  );
  const completedMatches = data?.matches?.items.filter((match) => match.status === "final").length ?? 0;
  const predictedMatches = data?.tournaments?.tournaments.reduce(
    (total, row) => total + row.matches_predicted,
    0
  ) ?? 0;
  const tournamentWarnings = data?.tournaments?.tournaments.reduce(
    (total, row) => total + row.warnings.length,
    0
  ) ?? 0;

  if (loading || !data) {
    return (
      <main className="model-shell">
        <div className="state">Loading overview...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">WC26</p>
          <h1>Executive Overview</h1>
        </div>
      </header>

      <section className="kpi-grid" aria-label="Overview KPIs">
        <div>
          <span>Upcoming matches</span>
          <strong>{upcomingMatches.length}</strong>
        </div>
        <div>
          <span>Predicted matches</span>
          <strong>{predictedMatches}</strong>
        </div>
        <div>
          <span>Final matches</span>
          <strong>{completedMatches}</strong>
        </div>
        <div>
          <span>Data warnings</span>
          <strong>{tournamentWarnings}</strong>
        </div>
      </section>

      <section className="dashboard-two-col">
        <section className="dashboard-panel">
          <h2>Upcoming WC26 matches</h2>
          <div className="call-list">
            {upcomingMatches.length > 0 ? (
              upcomingMatches.map((match) => (
                <a className="call-row" href={`/matches/${match.match_id}`} key={match.match_id}>
                  <div>
                    <strong>
                      {match.home_team.name} vs {match.away_team.name}
                    </strong>
                    <span>
                      {[match.stage, match.round].filter(Boolean).join(" / ")} ·{" "}
                      {formatDate(match.kickoff_at)}
                    </span>
                  </div>
                  <div>
                    <strong>{match.competition.name}</strong>
                    <span>{match.status}</span>
                  </div>
                </a>
              ))
            ) : (
              <div className="state state-compact">No upcoming matches loaded</div>
            )}
          </div>
        </section>

        <section className="dashboard-panel">
          <h2>WC26 tournament coverage</h2>
          <div className="quality-grid">
            {(data.tournaments?.tournaments ?? []).map((row) => (
              <a href={`/tournaments/${row.competition.id}`} key={row.competition.id}>
                <span>{row.data_health_status}</span>
                <strong>{row.competition.name}</strong>
                <small>
                  {row.upcoming_matches} upcoming · {row.completed_matches} completed
                </small>
              </a>
            ))}
          </div>
        </section>
      </section>

      <section className="dashboard-panel">
        <h2>Data and tournament risk</h2>
        <div className="quality-grid">
          {(data.tournaments?.tournaments ?? []).map((row) => (
            <a href={`/tournaments/${row.competition.id}`} key={row.competition.id}>
              <span>{row.data_health_status}</span>
              <strong>{row.competition.name}</strong>
              <small>
                {row.upcoming_matches} upcoming · {row.matches_predicted} predicted
              </small>
            </a>
          ))}
        </div>
      </section>
    </main>
  );
}
