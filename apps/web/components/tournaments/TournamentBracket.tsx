"use client";

import type { ReactElement } from "react";

import type { TournamentStandingsResponse } from "@/lib/api";

export function TournamentBracket({
  data
}: {
  data: TournamentStandingsResponse;
}): ReactElement {
  if (data.bracket_rounds.length === 0) {
    return <div className="state state-compact">No knockout bracket data yet</div>;
  }

  return (
    <div className="tournament-bracket">
      {data.bracket_rounds.map((round) => (
        <article key={`${round.stage}-${round.round}`}>
          <strong>{[round.stage, round.round].filter(Boolean).join(" / ")}</strong>
          <span>
            {round.completed} completed · {round.predicted} predicted
          </span>
        </article>
      ))}
    </div>
  );
}

