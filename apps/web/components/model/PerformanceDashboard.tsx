"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchModelPerformance,
  type MetricComparisonRow,
  type ModelPerformanceResponse,
  type ModelWarning,
  type PredictionCall,
  type RollingMetricRow
} from "@/lib/api";

function formatMetric(value: number | undefined): string {
  return value === undefined ? "n/a" : value.toFixed(3);
}

function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined ? "n/a" : `${Math.round(value * 100)}%`;
}

function metricLabel(metricName: string): string {
  return {
    log_loss: "Log loss",
    brier_score: "Brier",
    ranked_probability_score: "RPS"
  }[metricName] ?? metricName;
}

function LineChart({ rows }: { rows: RollingMetricRow[] }): ReactElement {
  const activeRows = rows.filter(
    (row) => row.model_key === "active_model" && row.metric_name === "log_loss"
  );
  const values = activeRows.length > 0 ? activeRows : rows.slice(0, 8);
  const maxValue = Math.max(1, ...values.map((row) => row.metric_value));
  const points = values.map((row, index) => {
    const x = values.length <= 1 ? 190 : 20 + (index / (values.length - 1)) * 340;
    const y = 120 - (row.metric_value / maxValue) * 90;
    return `${x},${y}`;
  });
  return (
    <svg className="metric-line-chart" viewBox="0 0 380 140" role="img" aria-label="Rolling log loss">
      <line x1="20" y1="120" x2="360" y2="120" />
      <line x1="20" y1="20" x2="20" y2="120" />
      {points.length > 0 ? <polyline points={points.join(" ")} /> : null}
      {points.map((point) => {
        const [x, y] = point.split(",");
        return <circle key={point} cx={x} cy={y} r="4" />;
      })}
    </svg>
  );
}

function ComparisonTable({ rows }: { rows: MetricComparisonRow[] }): ReactElement {
  return (
    <div className="table-wrap dashboard-table">
      <table>
        <thead>
          <tr>
            <th>Model</th>
            <th>Log loss</th>
            <th>Brier</th>
            <th>RPS</th>
            <th>Sample</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.model_key}>
              <td>
                <strong>{row.label}</strong>
                <span>{row.model_version}</span>
              </td>
              <td>{formatMetric(row.metrics.log_loss)}</td>
              <td>{formatMetric(row.metrics.brier_score)}</td>
              <td>{formatMetric(row.metrics.ranked_probability_score)}</td>
              <td>{row.sample_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function CallList({ title, calls }: { title: string; calls: PredictionCall[] }): ReactElement {
  return (
    <section className="dashboard-panel">
      <h2>{title}</h2>
      <div className="call-list">
        {calls.length === 0 ? <div className="state state-compact">No scored calls yet</div> : null}
        {calls.map((call) => (
          <article className="call-row" key={call.prediction_id}>
            <div>
              <strong>
                {call.home_team} vs {call.away_team}
              </strong>
              <span>
                Pred {call.predicted_class} · Result {call.result_wdl} · {call.confidence}
              </span>
            </div>
            <div>
              <strong>{formatMetric(call.log_loss)}</strong>
              <span>{formatPercent(call.top_probability)}</span>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function WarningList({ warnings }: { warnings: ModelWarning[] }): ReactElement {
  return (
    <section className="dashboard-panel">
      <h2>Warnings</h2>
      <div className="warning-list">
        {warnings.map((warning) => (
          <article className={`warning-row warning-${warning.severity}`} key={warning.code}>
            <strong>{warning.code.replaceAll("_", " ")}</strong>
            <span>{warning.message}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

export function PerformanceDashboard(): ReactElement {
  const [data, setData] = useState<ModelPerformanceResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    fetchModelPerformance()
      .then((payload) => {
        if (alive) {
          setData(payload);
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

  const active = useMemo(
    () => data?.model_comparison.find((row) => row.model_key === "active_model"),
    [data]
  );

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load model performance"
          error={error}
          fallbackEndpoint="/api/model/performance"
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading model performance...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Model</p>
          <h1>Model Performance</h1>
        </div>
      </header>
      <section className="tabs" aria-label="Model sections">
        <a href="/model">Command Center</a>
        <a href="/matches">Matches</a>
        <span className="tab-active">Performance</span>
        <a href="/model/calibration">Calibration</a>
        <a href="/model/runs">Runs</a>
      </section>
      <section className="kpi-grid">
        <div>
          <span>Scored predictions</span>
          <strong>{data.summary.scored_predictions}</strong>
        </div>
        <div>
          <span>Active log loss</span>
          <strong>{formatMetric(active?.metrics.log_loss)}</strong>
        </div>
        <div>
          <span>Active Brier</span>
          <strong>{formatMetric(active?.metrics.brier_score)}</strong>
        </div>
        <div>
          <span>Warnings</span>
          <strong>{data.summary.warnings_count}</strong>
        </div>
      </section>
      <section className="dashboard-panel">
        <h2>Rolling log loss</h2>
        <LineChart rows={data.rolling_metrics} />
      </section>
      <section className="dashboard-panel">
        <h2>Model comparison</h2>
        <ComparisonTable rows={data.model_comparison} />
      </section>
      <div className="dashboard-two-col">
        <CallList title="Best calls" calls={data.best_calls} />
        <CallList title="Worst calls" calls={data.worst_calls} />
      </div>
      <WarningList warnings={data.warnings} />
    </main>
  );
}
