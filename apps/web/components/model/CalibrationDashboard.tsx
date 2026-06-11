"use client";

import { useEffect, useMemo, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchModelCalibration,
  fetchModelRuns,
  type CalibrationBucket,
  type ConfidenceBucket,
  type ModelCalibrationResponse,
  type ModelRunsResponse
} from "@/lib/api";
import {
  formatDateTime,
  latestTrainedCalibrationRun
} from "@/components/model/model-run-utils";

function formatMetric(value: number | null | undefined): string {
  return value === null || value === undefined ? "n/a" : value.toFixed(3);
}

function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined ? "n/a" : `${Math.round(value * 100)}%`;
}

function classLabel(value: "H" | "D" | "A"): string {
  return { H: "Home win", D: "Draw", A: "Away win" }[value];
}

function BucketBars({ buckets }: { buckets: CalibrationBucket[] }): ReactElement {
  const visible = buckets.filter((bucket) => bucket.count > 0);
  return (
    <div className="calibration-bars">
      {visible.map((bucket) => (
        <article className="calibration-bar-row" key={`${bucket.outcome_class}-${bucket.bucket_index}`}>
          <div>
            <strong>{bucket.label}</strong>
            <span>{bucket.count} predictions</span>
          </div>
          <div className="bar-track" aria-label={`${bucket.label} calibration`}>
            <span
              className="bar-fill bar-predicted"
              style={{ width: `${Math.round((bucket.avg_predicted ?? 0) * 100)}%` }}
            />
            <span
              className="bar-fill bar-observed"
              style={{ width: `${Math.round((bucket.observed_rate ?? 0) * 100)}%` }}
            />
          </div>
          <div>
            <span>Pred {formatPercent(bucket.avg_predicted)}</span>
            <span>Obs {formatPercent(bucket.observed_rate)}</span>
          </div>
        </article>
      ))}
      {visible.length === 0 ? <div className="state state-compact">No bucket data yet</div> : null}
    </div>
  );
}

function ConfidenceTable({ buckets }: { buckets: ConfidenceBucket[] }): ReactElement {
  return (
    <div className="table-wrap dashboard-table">
      <table>
        <thead>
          <tr>
            <th>Bucket</th>
            <th>Count</th>
            <th>Accuracy</th>
            <th>Avg confidence</th>
            <th>Log loss</th>
          </tr>
        </thead>
        <tbody>
          {buckets.map((bucket) => (
            <tr key={bucket.label}>
              <td>{bucket.label}</td>
              <td>{bucket.count}</td>
              <td>{formatPercent(bucket.accuracy)}</td>
              <td>{formatPercent(bucket.avg_confidence)}</td>
              <td>{formatMetric(bucket.avg_log_loss)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function CalibrationDashboard(): ReactElement {
  const [data, setData] = useState<ModelCalibrationResponse | null>(null);
  const [runs, setRuns] = useState<ModelRunsResponse | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    Promise.all([fetchModelCalibration(), fetchModelRuns()])
      .then(([calibrationPayload, runsPayload]) => {
        if (alive) {
          setData(calibrationPayload);
          setRuns(runsPayload);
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

  const bucketsByClass = useMemo(() => {
    return {
      H: data?.classwise_buckets.filter((bucket) => bucket.outcome_class === "H") ?? [],
      D: data?.classwise_buckets.filter((bucket) => bucket.outcome_class === "D") ?? [],
      A: data?.classwise_buckets.filter((bucket) => bucket.outcome_class === "A") ?? []
    };
  }, [data]);
  const latestRun = runs?.runs[0] ?? null;
  const trainedRun = useMemo(() => latestTrainedCalibrationRun(runs?.runs ?? []), [runs?.runs]);
  const hasCalibrationMismatch =
    latestRun !== null &&
    trainedRun !== null &&
    latestRun.calibration_version !== trainedRun.calibration_version;

  if (error) {
    return (
      <main className="model-shell">
        <ApiErrorNotice
          title="Could not load calibration"
          error={error}
          fallbackEndpoint="/api/model/calibration"
        />
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading calibration...</div>
      </main>
    );
  }

  return (
    <main className="model-shell dashboard-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Model Operations</p>
          <h1>Calibration</h1>
        </div>
        <div className="header-meta">
          <span>Generated {formatDateTime(data.generated_at)}</span>
        </div>
      </header>
      <section className="tabs model-tabs" aria-label="Model sections">
        <a href="/model">Command Center</a>
        <a href="/matches">Matches</a>
        <a href="/model/performance">Performance</a>
        <span className="tab-active">Calibration</span>
        <a href="/model/runs">Runs</a>
      </section>
      <section className="kpi-grid">
        <div>
          <span>Sample</span>
          <strong>{data.sample_count}</strong>
          <small>Scored predictions</small>
        </div>
        <div>
          <span>Draw calibration error</span>
          <strong>{formatMetric(data.draw_calibration_error)}</strong>
          <small>Target tolerance 0.050</small>
        </div>
        <div className="kpi-mono">
          <span>Latest trained calibration</span>
          <strong>{trainedRun?.calibration_version ?? "n/a"}</strong>
          <small>{trainedRun ? trainedRun.run_id : "No trained run"}</small>
        </div>
        <div className="kpi-mono">
          <span>Latest run calibration</span>
          <strong>{latestRun?.calibration_version ?? "n/a"}</strong>
          <small>{latestRun ? latestRun.run_id : "No run loaded"}</small>
        </div>
        <div>
          <span>Warnings</span>
          <strong>{data.warnings.length}</strong>
          <small>Calibration diagnostics</small>
        </div>
      </section>
      {hasCalibrationMismatch ? (
        <section className="ops-note ops-note-warning">
          <strong>Calibration attention</strong>
          <span>Newest run is uncalibrated while a trained calibration is available.</span>
          <small>
            Latest run uses {latestRun.calibration_version}; trained calibration is{" "}
            {trainedRun.calibration_version}.
          </small>
        </section>
      ) : null}
      <div className="dashboard-three-col">
        {(["H", "D", "A"] as const).map((className) => (
          <section className="dashboard-panel" key={className}>
            <h2>{classLabel(className)}</h2>
            <BucketBars buckets={bucketsByClass[className]} />
          </section>
        ))}
      </div>
      <section className="dashboard-panel">
        <h2>Confidence buckets</h2>
        <ConfidenceTable buckets={data.confidence_buckets} />
      </section>
      <section className="dashboard-panel">
        <h2>Warnings</h2>
        <div className="warning-list">
          {data.warnings.map((warning) => (
            <article className={`warning-row warning-${warning.severity}`} key={warning.code}>
              <strong>{warning.code.replaceAll("_", " ")}</strong>
              <span>{warning.message}</span>
            </article>
          ))}
        </div>
      </section>
    </main>
  );
}
