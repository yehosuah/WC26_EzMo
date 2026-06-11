"use client";

import type { ReactElement } from "react";

import type { TournamentModelSummaryResponse } from "@/lib/api";

function formatMetric(value: number | null): string {
  return value === null ? "n/a" : value.toFixed(3);
}

function formatPercent(value: number | null): string {
  return value === null ? "n/a" : `${Math.round(value * 100)}%`;
}

export function TournamentModelSummary({
  data
}: {
  data: TournamentModelSummaryResponse;
}): ReactElement {
  return (
    <div className="tournament-tab-panel">
      <section className="kpi-grid">
        <div>
          <span>Log loss</span>
          <strong>{formatMetric(data.log_loss)}</strong>
        </div>
        <div>
          <span>Multiclass Brier</span>
          <strong>{formatMetric(data.multiclass_brier)}</strong>
        </div>
        <div>
          <span>Average confidence</span>
          <strong>{formatPercent(data.average_confidence)}</strong>
        </div>
        <div>
          <span>Data completeness</span>
          <strong>{formatPercent(data.data_completeness)}</strong>
        </div>
      </section>

      <section className="dashboard-panel">
        <h2>Calibration</h2>
        <div className="calibration-bars">
          {data.calibration.map((row) => (
            <article className="calibration-bar-row" key={row.outcome_class}>
              <div>
                <strong>{row.outcome_class}</strong>
                <span>
                  predicted {formatPercent(row.average_predicted)} · observed{" "}
                  {formatPercent(row.observed_rate)}
                </span>
              </div>
              <div className="calibration-mini-chart" aria-hidden="true">
                <span style={{ width: `${Math.round(row.average_predicted * 100)}%` }} />
                <i style={{ width: `${Math.round((row.observed_rate ?? 0) * 100)}%` }} />
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="dashboard-panel">
        <h2>Versions</h2>
        <div className="tournament-version-list">
          <span>{data.model_versions.join(", ") || "No model version"}</span>
          <span>{data.feature_versions.join(", ") || "No feature version"}</span>
          <span>{data.calibration_versions.join(", ") || "No calibration version"}</span>
        </div>
      </section>
    </div>
  );
}

