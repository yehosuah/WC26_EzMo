"use client";

import type { ReactElement } from "react";

import type { TournamentSummaryRow } from "@/lib/api";

function formatDate(value: string | null): string {
  if (!value) {
    return "No upcoming kickoff";
  }
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

export function TournamentHeader({ summary }: { summary: TournamentSummaryRow }): ReactElement {
  return (
    <header className="model-header tournament-header">
      <div>
        <p className="section-label">Tournament</p>
        <h1>{summary.competition.name}</h1>
        <div className="tournament-meta">
          <span>{summary.current_stage ?? "Stage pending"}</span>
          <span>{summary.season ?? "Season pending"}</span>
          <span>{formatDate(summary.next_kickoff_at)}</span>
        </div>
      </div>
      <div className="status-pair">
        <span className={`status status-${summary.data_health_status}`}>
          {summary.data_health_status}
        </span>
      </div>
    </header>
  );
}

