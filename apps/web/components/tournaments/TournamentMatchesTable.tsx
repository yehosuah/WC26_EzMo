"use client";

import type { ReactElement } from "react";

import type { TournamentMatchesResponse } from "@/lib/api";

function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function resultLabel(match: TournamentMatchesResponse["matches"][number]): string {
  if (match.result.target_wdl === null) {
    return "Pending";
  }
  return `${match.result.home_score_ft}-${match.result.away_score_ft} / ${match.result.target_wdl}`;
}

export function TournamentMatchesTable({
  data
}: {
  data: TournamentMatchesResponse;
}): ReactElement {
  return (
    <section className="table-wrap tournament-table">
      <table>
        <thead>
          <tr>
            <th>Date</th>
            <th>Round</th>
            <th>Home</th>
            <th>Away</th>
            <th>Probabilities</th>
            <th>Confidence</th>
            <th>Importance</th>
            <th>Result</th>
            <th>Model score</th>
          </tr>
        </thead>
        <tbody>
          {data.matches.map((match) => (
            <tr key={match.match_id}>
              <td>{new Date(match.kickoff_at).toLocaleDateString("en")}</td>
              <td>{[match.stage, match.round].filter(Boolean).join(" / ")}</td>
              <td>{match.home_team.name}</td>
              <td>{match.away_team.name}</td>
              <td>
                {match.prediction ? (
                  <div className="probability-triplet">
                    <span>p_home {formatPercent(match.prediction.probabilities.p_home)}</span>
                    <span>p_draw {formatPercent(match.prediction.probabilities.p_draw)}</span>
                    <span>p_away {formatPercent(match.prediction.probabilities.p_away)}</span>
                  </div>
                ) : (
                  "No prediction"
                )}
              </td>
              <td>{match.prediction?.confidence ?? "n/a"}</td>
              <td>{match.importance}</td>
              <td>{resultLabel(match)}</td>
              <td>
                {match.prediction?.log_loss === null || match.prediction === null
                  ? "n/a"
                  : match.prediction.log_loss.toFixed(3)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

