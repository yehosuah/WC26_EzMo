"use client";

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchModelSummary,
  type ModelCommandCenterResponse,
  type ModelDisagreementRow,
  type ModelStaleInputRow,
  type ModelWarning
} from "@/lib/api";
import { formatDateTime, formatInteger, formatMetric, runStatusClass } from "@/components/model/model-run-utils";

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function baselineLabel(value: string): string {
  return value.replaceAll("_", " ");
}

function probabilityLabel(row: ModelDisagreementRow): string {
  const model = row.model_probabilities;
  return `H ${formatPercent(model.p_home)} / D ${formatPercent(model.p_draw)} / A ${formatPercent(model.p_away)}`;
}

function WarningsPanel({ warnings }: { warnings: ModelWarning[] }): ReactElement {
  return (
    <section className="dashboard-panel command-panel command-panel-tight">
      <div className="panel-heading">
        <div>
          <span>Operator focus</span>
          <h2>Action queue</h2>
        </div>
      </div>
      <div className="command-alert-list">
        {warnings.length === 0 ? <div className="state state-compact">Tournament slate is clean</div> : null}
        {warnings.map((warning) => (
          <article className={`command-alert command-alert-${warning.severity}`} key={warning.code}>
            <strong>{warning.code.replaceAll("_", " ")}</strong>
            <span>{warning.message}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

function DisagreementsTable({ rows }: { rows: ModelDisagreementRow[] }): ReactElement {
  return (
    <section className="dashboard-panel command-panel">
      <div className="panel-heading">
        <div>
          <span>Model vs baseline</span>
          <h2>Biggest upcoming fixture disagreements</h2>
        </div>
      </div>
      <div className="table-wrap dashboard-table compact-table command-table">
        <table>
          <thead>
            <tr>
              <th>Fixture</th>
              <th>Kickoff</th>
              <th>Baseline</th>
              <th>Gap</th>
              <th>Review</th>
              <th>Model probability</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={6}>No model-vs-baseline disagreements are available.</td>
              </tr>
            ) : null}
            {rows.map((row) => (
              <tr key={`${row.match_id}-${row.baseline}`}>
                <td>
                  <strong>{row.home_team}</strong>
                  <span>{row.away_team}</span>
                </td>
                <td>{formatDateTime(row.kickoff_at)}</td>
                <td>{baselineLabel(row.baseline)}</td>
                <td>
                  <span className="command-gap">{formatMetric(row.gap)}</span>
                </td>
                <td>
                  <strong className="command-review-label">{row.review_label}</strong>
                  <span className="command-review-reason">{row.review_reason}</span>
                </td>
                <td>{probabilityLabel(row)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function StaleInputsTable({ rows }: { rows: ModelStaleInputRow[] }): ReactElement {
  return (
    <section className="dashboard-panel command-panel">
      <div className="panel-heading">
        <div>
          <span>Input freshness</span>
          <h2>Stale inputs</h2>
        </div>
      </div>
      <div className="command-stale-list">
        {rows.length === 0 ? <div className="state state-compact">No stale tournament inputs</div> : null}
        {rows.map((row) => (
          <article className={`command-stale-row command-stale-${row.severity}`} key={`${row.match_id}-${row.code}`}>
            <div>
              <strong>{row.input_name}</strong>
              <span>
                {row.home_team} vs {row.away_team}
              </span>
            </div>
            <p>{row.message}</p>
          </article>
        ))}
      </div>
    </section>
  );
}

export function ModelCommandCenter(): ReactElement {
  const [data, setData] = useState<ModelCommandCenterResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    fetchModelSummary()
      .then((summary) => {
        if (alive) {
          setData(summary);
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
          title="Could not load model command center"
          error={error}
          fallbackEndpoint="/api/model/summary"
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading World Cup 2026 command center...</div>
      </main>
    );
  }

  const latestRun = data.latest_run;
  const coverage = data.prediction_coverage;
  const mismatch = data.calibration_mismatch;

  return (
    <main className="model-shell dashboard-shell command-center command-center-v2">
      <header className="model-header command-header command-header-v2">
        <div>
          <p className="section-label">World Cup 2026 only</p>
          <h1>Model Command Center</h1>
          <p className="command-subtitle">
            Current tournament slate for {data.tournament?.name ?? "FIFA World Cup 2026"} predictions.
          </p>
        </div>
        <div className="header-meta">
          <span>Generated {formatDateTime(data.generated_at)}</span>
          {latestRun ? <span className={runStatusClass(latestRun.status)}>{latestRun.status}</span> : null}
        </div>
      </header>

      <section className="tabs model-tabs" aria-label="Model sections">
        <span className="tab-active">Command Center</span>
        <a href="/matches">Matches</a>
        <a href="/model/performance">Performance</a>
        <a href="/model/calibration">Calibration</a>
        <a href="/model/runs">Runs</a>
      </section>

      <section className="command-hero-panel">
        <div>
          <span>Current tournament slate</span>
          <strong>{formatInteger(coverage.predicted_scheduled)} of {formatInteger(coverage.total_scheduled)}</strong>
          <small>scheduled fixtures have current predictions</small>
        </div>
        <div className="command-coverage-bar" aria-label="Prediction coverage">
          <span style={{ width: `${Math.round(coverage.coverage_rate * 100)}%` }} />
        </div>
      </section>

      <section className="kpi-grid command-kpis command-kpis-v2">
        <div className="kpi-featured">
          <span>Latest run</span>
          <strong>{latestRun?.model_version ?? "No run"}</strong>
          <small>{latestRun?.run_id ?? "Run predictions to start tournament ops"}</small>
        </div>
        <div>
          <span>Prediction coverage</span>
          <strong>{formatPercent(coverage.coverage_rate)}</strong>
          <small>{formatInteger(coverage.missing_scheduled)} missing scheduled fixtures</small>
        </div>
        <div>
          <span>Calibration mismatch</span>
          <strong>{mismatch.is_mismatch ? "Review" : "Aligned"}</strong>
          <small>{mismatch.latest_trained_calibration ?? "No trained calibration"}</small>
        </div>
        <div>
          <span>Stale inputs</span>
          <strong>{formatInteger(data.stale_inputs.length)}</strong>
          <small>current-slate issues</small>
        </div>
      </section>

      {mismatch.is_mismatch ? (
        <section className="ops-note ops-note-warning command-mismatch">
          <strong>Calibration mismatch</strong>
          <span>{mismatch.message}</span>
          <small>
            Latest run uses {mismatch.latest_run_calibration}; trained calibration is{" "}
            {mismatch.latest_trained_calibration}.
          </small>
        </section>
      ) : null}

      <section className="dashboard-two-col command-grid command-grid-primary">
        <DisagreementsTable rows={data.disagreements} />
        <div className="command-side-stack">
          <StaleInputsTable rows={data.stale_inputs} />
          <WarningsPanel warnings={data.warnings} />
        </div>
      </section>

      <section className="dashboard-panel command-panel command-run-strip">
        <div>
          <span>Latest run details</span>
          <strong>{latestRun ? `${latestRun.predictions_count} predictions` : "No prediction run"}</strong>
        </div>
        <div>
          <span>Feature version</span>
          <strong>{latestRun?.feature_version ?? "n/a"}</strong>
        </div>
        <div>
          <span>Calibration version</span>
          <strong>{latestRun?.calibration_version ?? "n/a"}</strong>
        </div>
        <div>
          <span>Started</span>
          <strong>{latestRun ? formatDateTime(latestRun.started_at) : "n/a"}</strong>
        </div>
      </section>
    </main>
  );
}
