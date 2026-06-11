"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import { fetchModelRuns, type ModelRunRow, type ModelRunsResponse } from "@/lib/api";
import {
  formatDateTime,
  formatInteger,
  latestTrainedCalibrationRun,
  runStatusClass
} from "@/components/model/model-run-utils";

function metadataSummary(run: ModelRunRow): string {
  const matchesPredicted = run.metadata.matches_predicted;
  const completedMatches = run.metadata.completed_matches_used;
  const parts = [
    typeof matchesPredicted === "number" ? `${matchesPredicted} predicted` : null,
    typeof completedMatches === "number" ? `${formatInteger(completedMatches)} completed used` : null
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : "No metadata";
}

export function ModelRunsView(): ReactElement {
  const [data, setData] = useState<ModelRunsResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    fetchModelRuns()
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

  const latestRun = data?.runs[0] ?? null;
  const trainedRun = useMemo(() => latestTrainedCalibrationRun(data?.runs ?? []), [data?.runs]);

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load model runs"
          error={error}
          fallbackEndpoint="/api/model/runs"
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading model runs...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Model Operations</p>
          <h1>Model Runs</h1>
        </div>
        <div className="header-meta">
          <span>Generated {formatDateTime(data.generated_at)}</span>
        </div>
      </header>

      <section className="tabs model-tabs" aria-label="Model sections">
        <a href="/model">Command Center</a>
        <a href="/matches">Matches</a>
        <a href="/model/performance">Performance</a>
        <a href="/model/calibration">Calibration</a>
        <span className="tab-active">Runs</span>
      </section>

      <section className="kpi-grid">
        <div className="kpi-mono">
          <span>Latest run</span>
          <strong>{latestRun?.run_id ?? "n/a"}</strong>
          <small>{latestRun?.model_version ?? "No run loaded"}</small>
        </div>
        <div>
          <span>Runs stored</span>
          <strong>{data.runs.length}</strong>
          <small>Prediction history</small>
        </div>
        <div className="kpi-mono">
          <span>Latest trained calibration</span>
          <strong>{trainedRun?.calibration_version ?? "n/a"}</strong>
          <small>{trainedRun?.run_id ?? "No trained calibration run"}</small>
        </div>
      </section>

      {data.runs.length === 0 ? (
        <section className="dashboard-panel">
          <div className="state state-compact">No model runs are stored yet</div>
        </section>
      ) : (
        <section className="dashboard-panel">
          <div className="panel-heading">
            <div>
              <span>Run history</span>
              <h2>Prediction runs</h2>
            </div>
          </div>
          <div className="table-wrap dashboard-table">
            <table>
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Model</th>
                  <th>Feature</th>
                  <th>Calibration</th>
                  <th>Status</th>
                  <th>Predictions</th>
                  <th>Started</th>
                  <th>Completed</th>
                  <th>Metadata</th>
                </tr>
              </thead>
              <tbody>
                {data.runs.map((run) => (
                  <tr key={run.run_id}>
                    <td>
                      <strong>{run.run_id}</strong>
                    </td>
                    <td>{run.model_version}</td>
                    <td>{run.feature_version}</td>
                    <td>{run.calibration_version}</td>
                    <td>
                      <span className={runStatusClass(run.status)}>{run.status}</span>
                    </td>
                    <td>{run.predictions_count}</td>
                    <td>{formatDateTime(run.started_at)}</td>
                    <td>{formatDateTime(run.completed_at)}</td>
                    <td>{metadataSummary(run)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </main>
  );
}
