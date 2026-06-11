"use client";

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchReports,
  type ModelWarning,
  type PredictionCall,
  type ReportsResponse
} from "@/lib/api";

function formatMetric(value: number): string {
  return value.toFixed(3);
}

function CallsTable({ title, calls }: { title: string; calls: PredictionCall[] }): ReactElement {
  return (
    <section className="dashboard-panel">
      <h2>{title}</h2>
      <div className="call-list">
        {calls.map((call) => (
          <article className="call-row" key={call.prediction_id}>
            <div>
              <strong>
                {call.home_team} vs {call.away_team}
              </strong>
              <span>
                Pred {call.predicted_class} · Result {call.result_wdl}
              </span>
            </div>
            <div>
              <strong>{formatMetric(call.log_loss)}</strong>
              <span>Log loss</span>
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
            <strong>{warning.severity}</strong>
            <span>{warning.message}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

export function ReportsOverview(): ReactElement {
  const [data, setData] = useState<ReportsResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    fetchReports()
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

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load reports"
          error={error}
          fallbackEndpoint="/api/reports"
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading reports...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Reports</p>
          <h1>{data.headline}</h1>
        </div>
      </header>
      <section className="kpi-grid">
        {data.kpis.map((kpi) => (
          <div className={`kpi-${kpi.status}`} key={kpi.label}>
            <span>{kpi.label}</span>
            <strong>{kpi.value}</strong>
          </div>
        ))}
      </section>
      <section className="dashboard-panel">
        <h2>Model comparison</h2>
        <div className="comparison-bars">
          {data.model_comparison.map((row) => (
            <article key={row.model_key}>
              <div>
                <strong>{row.label}</strong>
                <span>{row.sample_count} scored</span>
              </div>
              <meter min="0" max="2" value={row.metrics.log_loss ?? 0} />
              <span>{formatMetric(row.metrics.log_loss ?? 0)}</span>
            </article>
          ))}
        </div>
      </section>
      <div className="dashboard-two-col">
        <CallsTable title="Best calls" calls={data.best_calls} />
        <CallsTable title="Worst calls" calls={data.worst_calls} />
      </div>
      <WarningList warnings={data.warnings} />
    </main>
  );
}
