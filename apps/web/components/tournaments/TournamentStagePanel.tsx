"use client";

import type { ReactElement } from "react";

import type { TournamentMatchesResponse, TournamentStageResponse } from "@/lib/api";

function formatKickoff(value: string): string {
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

export function TournamentStagePanel({
  stage,
  matches
}: {
  stage: TournamentStageResponse;
  matches: TournamentMatchesResponse;
}): ReactElement {
  const upcoming = matches.matches.filter((match) => match.status === "scheduled").slice(0, 4);
  const completed = matches.matches.filter((match) => match.status === "final").slice(-4);

  return (
    <div className="tournament-tab-panel">
      <section className="kpi-grid">
        <div>
          <span>Current stage</span>
          <strong>{stage.current_stage ?? "n/a"}</strong>
        </div>
        <div>
          <span>Current round</span>
          <strong>{stage.current_round ?? "n/a"}</strong>
        </div>
        <div>
          <span>Stage type</span>
          <strong>{stage.stage_type}</strong>
        </div>
      </section>

      <section className="dashboard-panel">
        <h2>Stage pressure context</h2>
        <div className="warning-list">
          {stage.pressure_context.map((warning) => (
            <article className={`warning-row warning-${warning.severity}`} key={warning.code}>
              <strong>{warning.code}</strong>
              <span>{warning.message}</span>
            </article>
          ))}
        </div>
      </section>

      <section className="dashboard-two-col">
        <div className="dashboard-panel">
          <h2>Upcoming predictions</h2>
          <div className="call-list">
            {upcoming.map((match) => (
              <article className="call-row" key={match.match_id}>
                <div>
                  <strong>
                    {match.home_team.name} vs {match.away_team.name}
                  </strong>
                  <span>
                    {match.importance} · {formatKickoff(match.kickoff_at)}
                  </span>
                </div>
                <div>
                  <strong>{match.prediction?.confidence ?? "no prediction"}</strong>
                  <span>{match.prediction?.predicted_class ?? "n/a"}</span>
                </div>
              </article>
            ))}
          </div>
        </div>
        <div className="dashboard-panel">
          <h2>Completed results</h2>
          <div className="call-list">
            {completed.map((match) => (
              <article className="call-row" key={match.match_id}>
                <div>
                  <strong>
                    {match.home_team.name} vs {match.away_team.name}
                  </strong>
                  <span>{match.importance}</span>
                </div>
                <div>
                  <strong>
                    {match.result.home_score_ft}-{match.result.away_score_ft}
                  </strong>
                  <span>{match.result.target_wdl ?? "pending"}</span>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}

