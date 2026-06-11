"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import {
  fetchEndpointStatus,
  fetchMatches,
  fetchTeamChemistry,
  fetchTeamSquad,
  type DataQualityWarning,
  type EndpointStatus,
  type MatchListResponse,
  type PairChemistry,
  type PlayerRow,
  type TeamChemistryResponse,
  type TeamSquadResponse
} from "@/lib/api";

type TeamDetailState = {
  chemistry: TeamChemistryResponse;
  squad: TeamSquadResponse | null;
  matches: MatchListResponse | null;
  modelResultsStatus: EndpointStatus | null;
};

function formatScore(value: number): string {
  return value.toFixed(2);
}

function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function formatMoney(value: number | null): string {
  if (value === null) {
    return "Missing";
  }
  return `€${(value / 1_000_000).toFixed(1)}M`;
}

function formatDate(value: string): string {
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    year: "numeric"
  }).format(new Date(value));
}

function warningLabel(warning: DataQualityWarning): string {
  return warning.team_id ? `${warning.code} · ${warning.team_id}` : warning.code;
}

function ChemistryMetric({ label, value }: { label: string; value: number }): ReactElement {
  return (
    <div>
      <span>{label}</span>
      <strong>{formatScore(value)}</strong>
    </div>
  );
}

function ChemistryWarnings({ warnings }: { warnings: DataQualityWarning[] }): ReactElement | null {
  if (warnings.length === 0) {
    return null;
  }
  return (
    <section className="warning-list" aria-label="Team chemistry data quality warnings">
      {warnings.map((warning, index) => (
        <article key={`${warning.code}-${warning.team_id ?? "team"}-${index}`}>
          <strong>{warningLabel(warning)}</strong>
          <span>{warning.message}</span>
        </article>
      ))}
    </section>
  );
}

function EndpointStatusPanel({
  title,
  status,
  description
}: {
  title: string;
  status: EndpointStatus | null;
  description: string;
}): ReactElement {
  return (
    <section className="endpoint-panel" aria-label={title}>
      <div>
        <span>{title}</span>
        <strong>{status?.label ?? "Endpoint status unknown"}</strong>
      </div>
      <p>{description}</p>
      {status ? <code>{status.path}</code> : null}
    </section>
  );
}

function SquadTable({ players }: { players: PlayerRow[] }): ReactElement {
  return (
    <section className="table-wrap player-detail-table" aria-label="Team squad">
      <table>
        <thead>
          <tr>
            <th>Player</th>
            <th>Pos</th>
            <th>Country</th>
            <th>Value</th>
            <th>Minutes</th>
            <th>Starts</th>
          </tr>
        </thead>
        <tbody>
          {players.length > 0 ? (
            players.map((player) => (
              <tr key={player.player_id}>
                <td>
                  <a href={`/players/${player.player_id}`}>{player.name}</a>
                </td>
                <td>{player.position_group}</td>
                <td>{player.country_code ?? "INT"}</td>
                <td className={player.market_value_missing ? "cell-warning" : ""}>
                  {formatMoney(player.latest_market_value)}
                </td>
                <td>{player.recent_minutes}</td>
                <td>{player.recent_starts}</td>
              </tr>
            ))
          ) : (
            <tr>
              <td colSpan={6}>No squad players loaded</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

function TeamMatchesTable({
  matches,
  teamId
}: {
  matches: MatchListResponse | null;
  teamId: string;
}): ReactElement {
  const rows = matches?.items ?? [];
  return (
    <section className="table-wrap player-detail-table" aria-label="Team matches">
      <table>
        <thead>
          <tr>
            <th>Date</th>
            <th>Opponent</th>
            <th>Competition</th>
            <th>Status</th>
            <th>Result</th>
          </tr>
        </thead>
        <tbody>
          {rows.length > 0 ? (
            rows.map((match) => {
              const isHome = match.home_team.id === teamId;
              const opponent = isHome ? match.away_team : match.home_team;
              return (
                <tr key={match.match_id}>
                  <td>{formatDate(match.kickoff_at)}</td>
                  <td>{opponent.name}</td>
                  <td>{match.competition.name}</td>
                  <td>{match.status}</td>
                  <td>
                    {match.result.target_wdl ?? "Pending"}
                    {match.result.home_score_ft !== null && match.result.away_score_ft !== null
                      ? ` (${match.result.home_score_ft}-${match.result.away_score_ft})`
                      : ""}
                  </td>
                </tr>
              );
            })
          ) : (
            <tr>
              <td colSpan={5}>No team matches loaded</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

function ChemistryLinksTable({
  title,
  links
}: {
  title: string;
  links: PairChemistry[];
}): ReactElement {
  return (
    <section className="table-wrap player-detail-table" aria-label={title}>
      <table>
        <thead>
          <tr>
            <th>{title}</th>
            <th>Edge</th>
            <th>Side</th>
            <th>Score</th>
            <th>Certainty</th>
            <th>Minutes</th>
          </tr>
        </thead>
        <tbody>
          {links.length > 0 ? (
            links.map((link) => (
              <tr key={`${title}-${link.player_ids.join("-")}`}>
                <td>{link.player_ids.join(" / ")}</td>
                <td>{link.edge.join("-")}</td>
                <td>{link.side}</td>
                <td>{formatScore(link.score)}</td>
                <td>{formatPercent(link.certainty)}</td>
                <td>{link.minutes_together}</td>
              </tr>
            ))
          ) : (
            <tr>
              <td colSpan={6}>No chemistry links stored</td>
            </tr>
          )}
        </tbody>
      </table>
    </section>
  );
}

export function TeamDetailView({ teamId }: { teamId: string }): ReactElement {
  const [data, setData] = useState<TeamDetailState | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setError(null);
    const params = new URLSearchParams({
      page: "1",
      page_size: "10",
      team: teamId,
      sort: "kickoff_at",
      direction: "desc"
    });
    Promise.all([
      fetchTeamChemistry(teamId),
      fetchTeamSquad(teamId).catch(() => null),
      fetchMatches(params).catch(() => null),
      fetchEndpointStatus(`/api/teams/${teamId}/model-results`).catch(() => null)
    ])
      .then(([chemistry, squad, matches, modelResultsStatus]) => {
        if (alive) {
          setData({ chemistry, squad, matches, modelResultsStatus });
        }
      })
      .catch((apiError: Error) => {
        if (alive) {
          setError(apiError.message);
          setData(null);
        }
      });
    return () => {
      alive = false;
    };
  }, [teamId]);

  const rankedLinks = useMemo(() => {
    const links = data?.chemistry.pair_links ?? [];
    return [...links].sort((a, b) => b.score - a.score || a.player_ids.join("").localeCompare(b.player_ids.join("")));
  }, [data]);

  if (error) {
    return (
      <main className="model-shell">
        <div className="state state-error">
          <strong>Could not load team</strong>
          <span>{error}</span>
        </div>
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading team...</div>
      </main>
    );
  }

  const { chemistry } = data;
  const summary = chemistry.summary;
  const squadPlayers = data.squad?.players ?? [];
  const matchRows = data.matches?.items ?? [];
  const completedMatches = matchRows.filter((match) => match.status === "final").length;
  const upcomingMatches = matchRows.filter((match) => match.status !== "final").length;
  const squadValue = squadPlayers.reduce(
    (total, player) => total + (player.latest_market_value ?? 0),
    0
  );
  const bestLinks = rankedLinks.slice(0, 5);
  const weakestLinks = [...rankedLinks].reverse().slice(0, 5);

  return (
    <main className="model-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Team</p>
          <h1>{chemistry.team.name}</h1>
        </div>
        <span className="status status-available">{chemistry.feature_version}</span>
      </header>

      <nav className="tabs" aria-label="Team detail tabs">
        <a href="#overview">Overview</a>
        <a href="#squad">Squad</a>
        <a href="#chemistry">Chemistry</a>
        <a href="#matches">Matches</a>
        <a href="#model-results">Model Results</a>
      </nav>

      <section id="overview" className="lineup-section" aria-label="Team overview">
        <header className="section-heading">
          <div>
            <p className="section-label">Team detail</p>
            <h2>Overview</h2>
          </div>
          <span className="status status-available">{squadPlayers.length} player{squadPlayers.length === 1 ? "" : "s"}</span>
        </header>
        <section className="detail-grid lineup-feature-grid">
          <ChemistryMetric label="Team chemistry" value={summary.lineup_chemistry ?? 0} />
          <ChemistryMetric label="Lineup stability" value={summary.formation_stability ?? 0} />
          <ChemistryMetric label="Average certainty" value={summary.certainty ?? 0} />
          <div>
            <span>Squad value</span>
            <strong>{formatMoney(squadValue)}</strong>
          </div>
          <div>
            <span>Upcoming matches</span>
            <strong>{upcomingMatches}</strong>
          </div>
          <div>
            <span>Completed matches</span>
            <strong>{completedMatches}</strong>
          </div>
        </section>
      </section>

      <section id="squad" className="lineup-section" aria-label="Squad">
        <header className="section-heading">
          <div>
            <p className="section-label">Roster</p>
            <h2>Squad</h2>
          </div>
          <span className="status status-available">{squadPlayers.length} player{squadPlayers.length === 1 ? "" : "s"}</span>
        </header>
        <SquadTable players={squadPlayers} />
      </section>

      <section id="matches" className="lineup-section" aria-label="Match context">
        <header className="section-heading">
          <div>
            <p className="section-label">Schedule</p>
            <h2>Match Context</h2>
          </div>
          <a href={`/model?team=${encodeURIComponent(teamId)}`}>Open model matches</a>
        </header>
        <TeamMatchesTable matches={data.matches} teamId={teamId} />
      </section>

      <section id="model-results" className="lineup-section" aria-label="Model results">
        <header className="section-heading">
          <div>
            <p className="section-label">Team model quality</p>
            <h2>Model Results</h2>
          </div>
        </header>
        <EndpointStatusPanel
          title="Team model-results endpoint"
          status={data.modelResultsStatus}
          description="Team-specific calibration, home/away splits, and common error patterns need this backend view model."
        />
      </section>

      <section id="chemistry" className="lineup-section" aria-label="Team chemistry">
        <header className="section-heading">
          <div>
            <p className="section-label">Chemistry</p>
            <h2>Chemistry</h2>
          </div>
          <span className="status status-available">
            {new Date(chemistry.prediction_time_utc).toLocaleDateString()}
          </span>
        </header>

        <section className="detail-grid lineup-feature-grid" aria-label="Chemistry summary">
          <ChemistryMetric label="Overall" value={summary.lineup_chemistry ?? 0} />
          <ChemistryMetric label="Central spine" value={summary.central_spine_continuity ?? 0} />
          <ChemistryMetric label="Left-side chemistry" value={summary.left_side_chemistry ?? 0} />
          <ChemistryMetric label="Right-side chemistry" value={summary.right_side_chemistry ?? 0} />
          <ChemistryMetric label="Defensive unit" value={summary.defensive_chemistry ?? 0} />
          <ChemistryMetric label="Midfield unit" value={summary.midfield_chemistry ?? 0} />
          <ChemistryMetric label="Attacking unit" value={summary.attacking_chemistry ?? 0} />
          <ChemistryMetric label="Certainty" value={summary.certainty ?? 0} />
        </section>

        <ChemistryWarnings warnings={chemistry.warnings} />

        <section className="dashboard-two-col" aria-label="Chemistry links">
          <ChemistryLinksTable title="Best links" links={bestLinks} />
          <ChemistryLinksTable title="Weakest links" links={weakestLinks} />
        </section>
      </section>
    </main>
  );
}
