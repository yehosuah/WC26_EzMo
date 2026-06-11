"use client";

import type { ReactElement } from "react";

import type { TournamentStandingsResponse } from "@/lib/api";

export function StandingsTable({
  data
}: {
  data: TournamentStandingsResponse;
}): ReactElement {
  return (
    <section className="table-wrap tournament-table">
      <table>
        <thead>
          <tr>
            <th>Rank</th>
            <th>Team</th>
            <th>P</th>
            <th>W</th>
            <th>D</th>
            <th>L</th>
            <th>GF</th>
            <th>GA</th>
            <th>GD</th>
            <th>Pts</th>
            <th>Form</th>
          </tr>
        </thead>
        <tbody>
          {data.standings.map((row) => (
            <tr key={row.team.id}>
              <td>{row.rank}</td>
              <td>{row.team.name}</td>
              <td>{row.played}</td>
              <td>{row.won}</td>
              <td>{row.drawn}</td>
              <td>{row.lost}</td>
              <td>{row.goals_for}</td>
              <td>{row.goals_against}</td>
              <td>{row.goal_difference}</td>
              <td>{row.points}</td>
              <td>{row.form.join(" ") || "n/a"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

