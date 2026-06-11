"use client";

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import {
  fetchEndpointStatus,
  fetchPlayerDetail,
  type EndpointStatus,
  type PlayerDetailResponse
} from "@/lib/api";

type PlayerDetailState = {
  detail: PlayerDetailResponse;
  endpointStatuses: Record<string, EndpointStatus | null>;
};

function formatMoney(value: number | null): string {
  if (value === null) {
    return "Missing";
  }
  return `€${(value / 1_000_000).toFixed(1)}M`;
}

function formatDate(value: string | null): string {
  if (!value) {
    return "Open";
  }
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    year: "numeric"
  }).format(new Date(value));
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

export function PlayerDetailView({ playerId }: { playerId: string }): ReactElement {
  const [data, setData] = useState<PlayerDetailState | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setError(null);

    const endpointPaths = [
      `/api/players/${playerId}/summary`,
      `/api/players/${playerId}/ratings`,
      `/api/players/${playerId}/chemistry`,
      `/api/players/${playerId}/match-impact`,
      `/api/players/${playerId}/patterns`
    ];

    Promise.all([
      fetchPlayerDetail(playerId),
      ...endpointPaths.map((path) => fetchEndpointStatus(path).catch(() => null))
    ])
      .then(([detail, ...statuses]) => {
        if (alive) {
          setData({
            detail,
            endpointStatuses: Object.fromEntries(
              endpointPaths.map((path, index) => [path, statuses[index] ?? null])
            )
          });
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
  }, [playerId]);

  if (error) {
    return (
      <main className="model-shell">
        <div className="state state-error">
          <strong>Could not load player</strong>
          <span>{error}</span>
        </div>
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading player...</div>
      </main>
    );
  }

  const { detail } = data;
  const player = detail.player;
  const statusFor = (path: string): EndpointStatus | null => data.endpointStatuses[path] ?? null;

  return (
    <main className="model-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Player</p>
          <h1>{player.name}</h1>
        </div>
      </header>

      <nav className="tabs" aria-label="Player detail tabs">
        <a href="#overview">Overview</a>
        <a href="#performance">Performance</a>
        <a href="#role">Role</a>
        <a href="#chemistry">Chemistry</a>
        <a href="#match-impact">Match Impact</a>
        <a href="#patterns">Pattern Detection</a>
      </nav>

      <section id="overview" className="lineup-section" aria-label="Player overview">
        <header className="section-heading">
          <div>
            <p className="section-label">Player model inputs</p>
            <h2>Overview</h2>
          </div>
          <span className="status status-available">{player.position_group}</span>
        </header>
        <section className="detail-grid">
        <div>
          <span>Team</span>
          <strong>{player.current_team?.name ?? "Unmapped"}</strong>
        </div>
        <div>
          <span>Position</span>
          <strong>{player.position_group}</strong>
        </div>
        <div>
          <span>Market value</span>
          <strong>{formatMoney(player.latest_market_value)}</strong>
        </div>
        <div>
          <span>Recent minutes</span>
          <strong>{player.recent_minutes}</strong>
        </div>
        <div>
          <span>Recent starts</span>
          <strong>{player.recent_starts} starts</strong>
        </div>
      </section>
        <EndpointStatusPanel
          title="Player summary endpoint"
          status={statusFor(`/api/players/${playerId}/summary`)}
          description="Player rating, goal threat, pattern score, and model-impact score belong in the summary view model."
        />
        <EndpointStatusPanel
          title="Player ratings endpoint"
          status={statusFor(`/api/players/${playerId}/ratings`)}
          description="Position-adjusted ratings and replacement context need a dedicated ratings endpoint."
        />
      </section>

      {detail.warnings.length > 0 ? (
        <section className="warning-list" aria-label="Player data warnings">
          {detail.warnings.map((warning) => (
            <article key={warning.code}>
              <strong>{warning.code}</strong>
              <span>{warning.message}</span>
            </article>
          ))}
        </section>
      ) : null}

      <section id="performance" className="lineup-section" aria-label="Player performance">
        <header className="section-heading">
          <div>
            <p className="section-label">Recent production</p>
            <h2>Performance</h2>
          </div>
        </header>
        <section className="table-wrap player-detail-table" aria-label="Recent player stats">
          <table>
            <thead>
              <tr>
                <th>Match</th>
                <th>Team</th>
                <th>As of</th>
                <th>Pos</th>
                <th>Starter</th>
                <th>Minutes</th>
              </tr>
            </thead>
            <tbody>
              {detail.recent_stats.map((stat) => (
                <tr key={`${stat.match_id}-${stat.team_id}`}>
                  <td>{stat.match_id}</td>
                  <td>{stat.team_id}</td>
                  <td>{new Date(stat.as_of_date).toLocaleDateString()}</td>
                  <td>{stat.position_group}</td>
                  <td>{stat.is_starter ? "Yes" : "No"}</td>
                  <td>{stat.minutes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </section>

      <section id="role" className="lineup-section" aria-label="Player role">
        <header className="section-heading">
          <div>
            <p className="section-label">Squad status</p>
            <h2>Role</h2>
          </div>
        </header>
        <section className="table-wrap player-detail-table" aria-label="Player memberships">
          <table>
            <thead>
              <tr>
                <th>Team</th>
                <th>Status</th>
                <th>Shirt</th>
                <th>From</th>
                <th>To</th>
              </tr>
            </thead>
            <tbody>
              {detail.memberships.map((membership) => (
                <tr key={`${membership.team.id}-${membership.as_of_date}`}>
                  <td>{membership.team.name}</td>
                  <td>{membership.squad_status}</td>
                  <td>{membership.shirt_number ?? "n/a"}</td>
                  <td>{formatDate(membership.valid_from)}</td>
                  <td>{formatDate(membership.valid_to)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </section>

      <section id="chemistry" className="lineup-section" aria-label="Player chemistry">
        <header className="section-heading">
          <div>
            <p className="section-label">Co-start context</p>
            <h2>Chemistry</h2>
          </div>
        </header>
        <EndpointStatusPanel
          title="Player chemistry endpoint"
          status={statusFor(`/api/players/${playerId}/chemistry`)}
          description="Best partners, weakest links, side-zone relationships, and central-spine participation need this endpoint."
        />
      </section>

      <section id="match-impact" className="lineup-section" aria-label="Player match impact">
        <header className="section-heading">
          <div>
            <p className="section-label">Upcoming-match delta</p>
            <h2>Match Impact</h2>
          </div>
        </header>
        <EndpointStatusPanel
          title="Player match-impact endpoint"
          status={statusFor(`/api/players/${playerId}/match-impact`)}
          description="Starting/absence probability deltas and opponent matchup ratings need this endpoint."
        />
      </section>

      <section id="patterns" className="lineup-section" aria-label="Player pattern detection">
        <header className="section-heading">
          <div>
            <p className="section-label">Signal filtering</p>
            <h2>Pattern Detection</h2>
          </div>
        </header>
        <EndpointStatusPanel
          title="Player patterns endpoint"
          status={statusFor(`/api/players/${playerId}/patterns`)}
          description="Confirmed, weak, and ignored-as-isolated player patterns need this backend view model."
        />
      </section>
    </main>
  );
}
