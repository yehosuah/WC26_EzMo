"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";
import { useSearchParams } from "next/navigation";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchApiHealth,
  fetchDataHealth,
  fetchEndpointStatus,
  fetchOpsReadiness,
  fetchTournamentDataQuality,
  fetchTournaments,
  type ApiHealthResponse,
  type DataHealthJobStatus,
  type DataHealthResponse,
  type DataHealthSourceStatus,
  type EndpointStatus,
  type OpsReadinessResponse,
  type TournamentDataQualityResponse,
  type TournamentListResponse
} from "@/lib/api";

type DataHealthState = {
  health: ApiHealthResponse;
  backendHealth: DataHealthResponse;
  opsReadiness: OpsReadinessResponse;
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

function formatDateTime(value: string | null): string {
  if (!value) {
    return "never";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "n/a";
  }
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(date);
}

function SourceHealthRows({ sources }: { sources: DataHealthSourceStatus[] }): ReactElement {
  return (
    <section className="dashboard-panel" aria-label="Provider and source health">
      <div className="panel-heading">
        <div>
          <span>Providers</span>
          <h2>Provider & source health</h2>
        </div>
      </div>
      <div className="data-health-list">
        {sources.length === 0 ? <div className="state state-compact">No provider source rows reported.</div> : null}
        {sources.map((source) => (
          <article key={source.source_key}>
            <div>
              <strong>{source.source_key}</strong>
              <span>
                {source.source_type} · {source.records_seen} records · last success {formatDateTime(source.last_success_at)}
              </span>
              <span>{source.message}</span>
            </div>
            <span className={`status status-${source.status}`}>{source.status}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

function JobHealthRows({ jobs }: { jobs: DataHealthJobStatus[] }): ReactElement {
  return (
    <section className="dashboard-panel" aria-label="Job health">
      <div className="panel-heading">
        <div>
          <span>Jobs</span>
          <h2>Job health</h2>
        </div>
      </div>
      <div className="data-health-list">
        {jobs.length === 0 ? <div className="state state-compact">No backend job rows reported.</div> : null}
        {jobs.map((job) => (
          <article key={job.job_key}>
            <div>
              <strong>{job.job_key}</strong>
              <span>last success {formatDateTime(job.last_success_at)}</span>
              <span>{job.message}</span>
            </div>
            <span className={`status status-${job.status}`}>{job.status}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

function BackendHealthPanel({ health }: { health: DataHealthResponse }): ReactElement {
  const summary = health.summary;
  return (
    <section className="dashboard-panel" aria-label="Backend data health">
      <div className="panel-heading">
        <div>
          <span>Backend contract</span>
          <h2>Backend Data Health</h2>
        </div>
        <span className={`status status-${health.health_status}`}>{health.health_status}</span>
      </div>
      <section className="quality-grid">
        <article>
          <span>Missing predictions</span>
          <strong>{summary.missing_predictions}</strong>
        </article>
        <article>
          <span>Unscored predictions</span>
          <strong>{summary.unscored_predictions}</strong>
        </article>
        <article>
          <span>Open issues</span>
          <strong>{summary.open_issues}</strong>
        </article>
        <article>
          <span>Unmatched players</span>
          <strong>{summary.unmatched_players}</strong>
        </article>
      </section>
      <div className="warning-list">
        {health.checks.length === 0 ? <div className="state state-compact">No backend data-health checks are warning.</div> : null}
        {health.checks.map((warning, index) => (
          <article className={`warning-row warning-${warning.severity}`} key={warningKey(warning, index)}>
            <strong>{warning.code}</strong>
            <span>{warning.message}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

function readinessStatusClass(status: OpsReadinessResponse["status"] | OpsReadinessResponse["checks"][number]["status"]): string {
  return status === "ready" || status === "passed" ? "status status-healthy" : "status status-broken";
}

function OpsReadinessPanel({ readiness }: { readiness: OpsReadinessResponse }): ReactElement {
  const summary = readiness.summary;
  return (
    <section className="dashboard-panel" aria-label="Ops readiness">
      <div className="panel-heading">
        <div>
          <span>Readiness</span>
          <h2>Ops Readiness</h2>
        </div>
        <span className={readinessStatusClass(readiness.status)}>{readiness.status}</span>
      </div>
      <section className="quality-grid">
        <article>
          <span>Duplicate current predictions</span>
          <strong>{summary.duplicate_current_predictions}</strong>
        </article>
        <article>
          <span>Cleaned duplicates</span>
          <strong>{summary.duplicate_current_predictions_cleaned ?? 0}</strong>
        </article>
        <article>
          <span>Stale started jobs</span>
          <strong>{summary.stale_started_jobs}</strong>
        </article>
        <article>
          <span>Blocking source failures</span>
          <strong>{summary.source_health_problems}</strong>
        </article>
        <article>
          <span>Optional source caveats</span>
          <strong>{summary.source_health_caveats ?? 0}</strong>
        </article>
      </section>
      <div className="data-health-list">
        {readiness.checks.map((check) => (
          <article key={check.code}>
            <div>
              <strong>{check.code.replaceAll("_", " ")}</strong>
              <span>{check.message}</span>
              {check.cleaned_count ? <span>{check.cleaned_count} duplicate current prediction(s) cleaned</span> : null}
            </div>
            <span className={readinessStatusClass(check.status)}>{check.status}</span>
          </article>
        ))}
      </div>
    </section>
  );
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
      fetchDataHealth(),
      fetchOpsReadiness(),
      focusedEndpointPath ? fetchEndpointStatus(focusedEndpointPath) : Promise.resolve(null)
    ])
      .then(async ([health, tournaments, backendHealth, opsReadiness, focusedEndpoint]) => {
        const quality = await Promise.all(
          tournaments.tournaments.map((row) =>
            fetchTournamentDataQuality(row.competition.id)
          )
        );
        if (alive) {
          setData({ health, backendHealth, opsReadiness, tournaments, quality, focusedEndpoint });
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
          <span>Backend health</span>
          <strong>{data.backendHealth.health_status}</strong>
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

      <BackendHealthPanel health={data.backendHealth} />
      <OpsReadinessPanel readiness={data.opsReadiness} />

      <section className="dashboard-two-col">
        <SourceHealthRows sources={data.backendHealth.source_statuses} />
        <JobHealthRows jobs={data.backendHealth.job_statuses} />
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
