"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";
import { useSearchParams } from "next/navigation";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchApiHealth,
  fetchEndpointStatus,
  fetchTournamentDataQuality,
  fetchTournaments,
  type ApiHealthResponse,
  type EndpointStatus,
  type TournamentDataQualityResponse,
  type TournamentListResponse
} from "@/lib/api";

type DataHealthState = {
  health: ApiHealthResponse;
  tournaments: TournamentListResponse;
  quality: TournamentDataQualityResponse[];
  focusedEndpoint: EndpointStatus | null;
};

function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function warningKey(warning: { code: string }, index: number): string {
  return `${warning.code}-${index}`;
}

export function DataHealthView(): ReactElement {
  const searchParams = useSearchParams();
  const focusedEndpointPath = normalizeEndpointPath(searchParams.get("endpoint"));
  const [data, setData] = useState<DataHealthState | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    setError(null);
    Promise.all([
      fetchApiHealth(),
      fetchTournaments(),
      focusedEndpointPath ? fetchEndpointStatus(focusedEndpointPath) : Promise.resolve(null)
    ])
      .then(async ([health, tournaments, focusedEndpoint]) => {
        const quality = await Promise.all(
          tournaments.tournaments.map((row) =>
            fetchTournamentDataQuality(row.competition.id)
          )
        );
        if (alive) {
          setData({ health, tournaments, quality, focusedEndpoint });
        }
      })
      .catch((apiError: unknown) => {
        if (alive) {
          setError(apiError);
          setData(null);
        }
      });
    return () => {
      alive = false;
    };
  }, [focusedEndpointPath]);

  const aggregate = useMemo(() => {
    const rows = data?.quality ?? [];
    if (rows.length === 0) {
      return {
        completeness: 0,
        fixture: 0,
        result: 0,
        prediction: 0,
        scored: 0,
        lineup: 0,
        features: 0
      };
    }
    const avg = (selector: (row: TournamentDataQualityResponse) => number): number =>
      rows.reduce((total, row) => total + selector(row), 0) / rows.length;
    return {
      completeness: avg((row) => row.data_completeness),
      fixture: avg((row) => row.fixture_coverage),
      result: avg((row) => row.result_coverage),
      prediction: avg((row) => row.prediction_coverage),
      scored: avg((row) => row.scored_prediction_coverage),
      lineup: avg((row) => row.lineup_snapshot_coverage),
      features: avg((row) => row.feature_snapshot_coverage)
    };
  }, [data]);

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load data health"
          error={error}
          fallbackEndpoint={focusedEndpointPath || "/api/tournaments"}
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading data health...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Operations</p>
          <h1>Data Health</h1>
        </div>
      </header>

      {focusedEndpointPath ? (
        <section className="dashboard-panel endpoint-panel" aria-label="Focused endpoint">
          <div>
            <span>Focused endpoint</span>
            <strong>{data.focusedEndpoint?.label ?? "Endpoint status unknown"}</strong>
            <span>{data.focusedEndpoint ? `HTTP ${data.focusedEndpoint.status}` : "HTTP n/a"}</span>
          </div>
          <p>
            This check follows the failure breadcrumb from another cockpit page.
            It isolates the endpoint before assuming the whole Docker stack is down.
          </p>
          <code>{focusedEndpointPath}</code>
          {data.focusedEndpoint?.message ? <p>{data.focusedEndpoint.message}</p> : null}
        </section>
      ) : null}

      <section className="kpi-grid">
        <div>
          <span>API health</span>
          <strong>{data.health.status}</strong>
        </div>
        <div>
          <span>Active tournaments</span>
          <strong>{data.tournaments.tournaments.length}</strong>
        </div>
        <div>
          <span>Data completeness</span>
          <strong>{formatPercent(aggregate.completeness)}</strong>
        </div>
        <div>
          <span>Prediction coverage</span>
          <strong>{formatPercent(aggregate.prediction)}</strong>
        </div>
      </section>

      <section className="quality-grid">
        {[
          ["Fixture coverage", aggregate.fixture],
          ["Result coverage", aggregate.result],
          ["Prediction coverage", aggregate.prediction],
          ["Scored prediction coverage", aggregate.scored],
          ["Lineup snapshot coverage", aggregate.lineup],
          ["Feature snapshot coverage", aggregate.features]
        ].map(([label, value]) => (
          <article key={label}>
            <span>{label}</span>
            <strong>{formatPercent(Number(value))}</strong>
          </article>
        ))}
      </section>

      <section className="dashboard-panel">
        <h2>Tournament Quality</h2>
        <div className="data-health-list">
          {data.quality.map((row) => (
            <article key={row.competition.id}>
              <div>
                <strong>{row.competition.name}</strong>
                <span>{formatPercent(row.data_completeness)} complete</span>
              </div>
              <span className={`status status-${row.health_status}`}>{row.health_status}</span>
            </article>
          ))}
        </div>
      </section>

      <section className="dashboard-panel">
        <h2>Warnings</h2>
        <div className="warning-list">
          {data.quality.flatMap((row) =>
            row.warnings.map((warning, index) => (
              <article className={`warning-row warning-${warning.severity}`} key={`${row.competition.id}-${warningKey(warning, index)}`}>
                <strong>{warning.code}</strong>
                <span>{warning.message}</span>
              </article>
            ))
          )}
          {data.quality.every((row) => row.warnings.length === 0) ? (
            <div className="state state-compact">No data-health warnings</div>
          ) : null}
        </div>
      </section>
    </main>
  );
}

function normalizeEndpointPath(value: string | null): string {
  if (!value) {
    return "";
  }
  return value.startsWith("/") ? value : `/${value}`;
}
