"use client";

import type { ReactElement } from "react";

import type { TournamentDataQualityResponse } from "@/lib/api";

function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export function TournamentDataQualityPanel({
  data
}: {
  data: TournamentDataQualityResponse;
}): ReactElement {
  const coverageRows = [
    ["Fixture coverage", data.fixture_coverage],
    ["Result coverage", data.result_coverage],
    ["Prediction coverage", data.prediction_coverage],
    ["Scored prediction coverage", data.scored_prediction_coverage],
    ["Lineup snapshot coverage", data.lineup_snapshot_coverage],
    ["Feature snapshot coverage", data.feature_snapshot_coverage]
  ] as const;

  return (
    <div className="tournament-tab-panel">
      <section className="kpi-grid">
        <div>
          <span>Health</span>
          <strong>{data.health_status}</strong>
        </div>
        <div>
          <span>Completeness</span>
          <strong>{formatPercent(data.data_completeness)}</strong>
        </div>
      </section>

      <section className="quality-grid">
        {coverageRows.map(([label, value]) => (
          <article key={label}>
            <span>{label}</span>
            <strong>{formatPercent(value)}</strong>
          </article>
        ))}
      </section>

      <section className="dashboard-panel">
        <h2>Warnings</h2>
        <div className="warning-list">
          {data.warnings.length === 0 ? (
            <div className="state state-compact">No data-quality warnings</div>
          ) : null}
          {data.warnings.map((warning) => (
            <article className={`warning-row warning-${warning.severity}`} key={warning.code}>
              <strong>{warning.code}</strong>
              <span>{warning.message}</span>
            </article>
          ))}
        </div>
      </section>
    </div>
  );
}

