"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { fetchTournaments, type TournamentListResponse } from "@/lib/api";

export function TournamentsOverview(): ReactElement {
  const [data, setData] = useState<TournamentListResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    fetchTournaments()
      .then((payload) => {
        if (alive) {
          setData(payload);
        }
      })
      .catch((apiError: unknown) => {
        if (alive) {
          setError(apiError);
        }
      });
    return () => {
      alive = false;
    };
  }, []);

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load tournaments"
          error={error}
          fallbackEndpoint="/api/tournaments"
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading tournaments...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Tournament</p>
          <h1>Tournaments</h1>
        </div>
      </header>

      <section className="tournament-list" aria-label="Tournament list">
        {data.tournaments.length === 0 ? <div className="state">No tournaments found</div> : null}
        {data.tournaments.map((tournament) => (
          <Link
            className="tournament-card"
            href={`/tournaments/${tournament.competition.id}`}
            key={tournament.competition.id}
          >
            <header>
              <div>
                <strong>{tournament.competition.name}</strong>
                <span>{tournament.current_stage ?? "Stage pending"}</span>
              </div>
              <span className={`status status-${tournament.data_health_status}`}>
                {tournament.data_health_status}
              </span>
            </header>
            <div className="tournament-card-metrics">
              <span>{tournament.upcoming_matches} upcoming</span>
              <span>{tournament.completed_matches} completed</span>
              <span>{tournament.matches_predicted} predicted</span>
            </div>
          </Link>
        ))}
      </section>
    </main>
  );
}
