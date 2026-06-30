"use client";

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import { ApiErrorNotice } from "@/components/api-error-notice";
import {
  fetchModelArtifacts,
  fetchModelDrift,
  fetchModelFeatureImportance,
  fetchModelPerformance,
  fetchModelPromotionGates,
  fetchModelSummary,
  fetchModelThesisTracker,
  fetchPredictionAuditPack,
  fetchPublicationMemo,
  fetchSourceHealth,
  fetchTournamentSimulation,
  type ModelArtifactRow,
  type ModelArtifactsResponse,
  type ModelCommandCenterResponse,
  type ModelDisagreementRow,
  type ModelDriftMetric,
  type ModelDriftResponse,
  type ModelFeatureImportanceResponse,
  type ModelFeatureImportanceRow,
  type ModelPerformanceResponse,
  type ModelPromotionGate,
  type ModelPromotionGatesResponse,
  type ModelPublicationMemoResponse,
  type ModelStaleInputRow,
  type ModelThesisTrackerResponse,
  type ModelWarning,
  type PredictionAuditPackResponse,
  type SourceHealthResponse,
  type TournamentSimulationResponse,
  type TournamentTeamPathRow
} from "@/lib/api";
import { formatDateTime, formatInteger, formatMetric, runStatusClass } from "@/components/model/model-run-utils";

function formatPercent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

function formatSignedPercentagePoints(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(1)}pp`;
}

function baselineLabel(value: string): string {
  return value.replaceAll("_", " ");
}

function probabilityLabel(row: ModelDisagreementRow): string {
  const model = row.model_probabilities;
  return `H ${formatPercent(model.p_home)} / D ${formatPercent(model.p_draw)} / A ${formatPercent(model.p_away)}`;
}

type LifecycleData = {
  artifacts: ModelArtifactsResponse;
  featureImportance: ModelFeatureImportanceResponse;
  drift: ModelDriftResponse;
  performance: ModelPerformanceResponse;
  promotionGates: ModelPromotionGatesResponse;
  publicationMemo: ModelPublicationMemoResponse | null;
  auditPack: PredictionAuditPackResponse | null;
  thesisTracker: ModelThesisTrackerResponse;
  sourceHealth: SourceHealthResponse;
  simulation: TournamentSimulationResponse | null;
};

function statusClass(status: string): string {
  const normalized = status.toLowerCase().replaceAll("_", "-");
  if (["promoted", "active", "healthy"].includes(normalized)) {
    return "status status-healthy";
  }
  if (["candidate", "staging", "warning", "stale"].includes(normalized)) {
    return "status status-warning";
  }
  if (["failed", "critical", "broken"].includes(normalized)) {
    return "status status-broken";
  }
  return `status status-${normalized}`;
}

function gateStatusClass(status: ModelPromotionGate["status"]): string {
  if (status === "passed") {
    return "status status-healthy";
  }
  if (status === "warning") {
    return "status status-warning";
  }
  return "status status-broken";
}

function evidenceStatusClass(status: string): string {
  if (["present", "generated", "ready_to_publish", "publish", "publish_with_caveats"].includes(status)) {
    return "status status-healthy";
  }
  if (["stale", "screen_grade", "screen_grade_only"].includes(status)) {
    return "status status-warning";
  }
  return "status status-broken";
}

function shortVersion(value: string | null): string {
  if (!value) {
    return "n/a";
  }
  if (value.length <= 28) {
    return value;
  }
  return `${value.slice(0, 24)}...`;
}

function formatArtifactDate(value: string | null | undefined): string {
  if (!value) {
    return "n/a";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "n/a";
  }
  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "2-digit"
  }).format(date);
}

function latestPromotedArtifact(artifacts: ModelArtifactRow[]): ModelArtifactRow | null {
  return (
    artifacts.find((artifact) => artifact.model_key === "blender_v2" && artifact.status === "promoted") ??
    artifacts.find((artifact) => artifact.status === "promoted") ??
    artifacts[0] ??
    null
  );
}

function artifactStageLabel(artifact: ModelArtifactRow): string {
  if (artifact.status === "promoted") {
    return "Production";
  }
  if (artifact.status === "candidate") {
    return "Candidate";
  }
  return baselineLabel(artifact.status);
}

function ArtifactRegistryPanel({ artifacts }: { artifacts: ModelArtifactRow[] }): ReactElement {
  const visible = artifacts.slice(0, 6);
  return (
    <section className="dashboard-panel command-panel lifecycle-panel artifact-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Registry</span>
          <h2>Artifact Registry</h2>
        </div>
        <a className="panel-action-link" href="/model/runs">View runs</a>
      </div>
      <div className="artifact-list">
        {visible.length === 0 ? <div className="state state-compact">No registered model artifacts yet.</div> : null}
        {visible.map((artifact) => (
          <article key={artifact.artifact_id}>
            <div className="artifact-identity">
              <strong>{artifact.model_key}</strong>
              <span>{artifact.artifact_type}</span>
            </div>
            <div className="artifact-meta">
              <span>
                <small>Version</small>
                {shortVersion(artifact.model_version)}
              </span>
              <span>
                <small>Stage</small>
                <span className={statusClass(artifact.status)}>{artifactStageLabel(artifact)}</span>
              </span>
              <span title={formatDateTime(artifact.created_at)}>
                <small>Created</small>
                {formatArtifactDate(artifact.created_at)}
              </span>
            </div>
          </article>
        ))}
      </div>
      <footer className="lifecycle-panel-footer">
        <span>{formatInteger(artifacts.length)} artifacts registered</span>
      </footer>
    </section>
  );
}

function FeatureImportancePanel({ features }: { features: ModelFeatureImportanceRow[] }): ReactElement {
  const visible = features.slice(0, 9);
  return (
    <section className="dashboard-panel command-panel lifecycle-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Active model</span>
          <h2>Feature Importance</h2>
        </div>
        <strong>{visible[0]?.artifact_version ? `Model ${shortVersion(visible[0].artifact_version)}` : "Fixed blend"}</strong>
      </div>
      <div className="importance-list">
        {visible.length === 0 ? <div className="state state-compact">No feature importance available.</div> : null}
        {visible.map((feature) => {
          const value = feature.normalized_importance ?? feature.weight ?? 0;
          const lift = feature.validation_lift;
          const liftValue =
            lift && typeof lift.log_loss_lift === "number" ? lift.log_loss_lift : null;
          return (
            <article key={`${feature.source}-${feature.feature_name}`}>
              <div>
                <strong>{feature.feature_name}</strong>
                <span>
                  {feature.feature_group} · {feature.source}
                  {liftValue === null ? "" : ` · ${formatSignedPercentagePoints(liftValue)} lift`}
                </span>
              </div>
              <span>{formatPercent(value)}</span>
              <div className="importance-track" aria-label={`${feature.feature_name} importance`}>
                <i style={{ width: `${Math.max(2, Math.min(100, value * 100))}%` }} />
              </div>
            </article>
          );
        })}
      </div>
      <footer className="lifecycle-panel-footer">
        <span>{formatInteger(features.length)} active importance rows</span>
      </footer>
    </section>
  );
}

function DriftMonitorPanel({ drift }: { drift: ModelDriftResponse }): ReactElement {
  const visible = drift.metrics.slice(0, 7);
  const warningCodes = new Set(drift.warnings.map((warning) => warning.code));
  return (
    <section className="dashboard-panel command-panel lifecycle-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Monitoring</span>
          <h2>Drift Monitor</h2>
        </div>
        <strong>{formatInteger(drift.warnings.length)} warnings</strong>
      </div>
      <div className="drift-list">
        {visible.length === 0 ? <div className="state state-compact">No drift metrics available.</div> : null}
        {visible.map((metric) => (
          <article key={metric.metric_name}>
            <div>
              <strong>{metric.metric_name}</strong>
              <span>{formatInteger(metric.sample_count)} samples</span>
            </div>
            <span className={metric.delta !== null && metric.delta >= 0.2 ? "drift-score drift-score-warning" : "drift-score"}>
              {metric.latest_value === null ? "n/a" : formatMetric(metric.latest_value)}
            </span>
            <small>{metric.delta === null ? "No delta" : `Delta ${formatMetric(metric.delta)}`}</small>
          </article>
        ))}
      </div>
      {warningCodes.size > 0 ? (
        <div className="lifecycle-warning-strip">
          {[...warningCodes].slice(0, 3).map((code) => <span key={code}>{code}</span>)}
        </div>
      ) : null}
    </section>
  );
}

function TournamentSimulationPanel({ simulation }: { simulation: TournamentSimulationResponse | null }): ReactElement {
  const rows = [...(simulation?.team_paths ?? [])]
    .sort((left, right) => right.advance_group - left.advance_group || left.group_rank - right.group_rank)
    .slice(0, 6);
  return (
    <section className="dashboard-panel command-panel lifecycle-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Monte Carlo</span>
          <h2>Tournament Simulation</h2>
        </div>
        <strong>{simulation ? `${formatInteger(simulation.simulations)} runs` : "No tournament"}</strong>
      </div>
      <div className="simulation-list">
        {rows.length === 0 ? <div className="state state-compact">Simulation unavailable until tournament data is loaded.</div> : null}
        {rows.map((row) => (
          <article key={row.team.id}>
            <div>
              <strong>{row.team.name}</strong>
              <span>Rank {row.group_rank} · {formatMetric(row.expected_points)} expected pts</span>
            </div>
            <span>{formatPercent(row.advance_group)}</span>
            <div className="simulation-track" aria-label={`${row.team.name} advancement`}>
              <i style={{ width: `${Math.max(2, Math.min(100, row.advance_group * 100))}%` }} />
            </div>
          </article>
        ))}
      </div>
      <footer className="lifecycle-panel-footer">
        <span>
          Top outcome {topSimulationOutcome(rows)}
        </span>
      </footer>
    </section>
  );
}

function topSimulationOutcome(rows: TournamentTeamPathRow[]): string {
  const top = rows[0];
  if (!top) {
    return "n/a";
  }
  return `${top.team.name} advance ${formatPercent(top.advance_group)}`;
}

function sourceHealthSummaryLabel(sourceHealth: SourceHealthResponse): string {
  const summary = sourceHealth.summary;
  return `${summary.healthy} healthy / ${summary.warning} warning / ${summary.stale} stale / ${summary.broken} broken`;
}

function confidenceMixLabel(counts: ModelCommandCenterResponse["prediction_distribution"]["confidence_counts"]): string {
  return `low ${formatInteger(counts.low)} / med ${formatInteger(counts.medium)} / high ${formatInteger(counts.high)}`;
}

function SourceHealthPanel({ sourceHealth }: { sourceHealth: SourceHealthResponse }): ReactElement {
  const visible = sourceHealth.sources.slice(0, 5);
  return (
    <section className="dashboard-panel command-panel lifecycle-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Provider feeds</span>
          <h2>Source Health</h2>
        </div>
        <span className={statusClass(sourceHealth.health_status)}>
          {sourceHealth.health_status} overall
        </span>
      </div>
      <div className="data-health-list">
        {visible.length === 0 ? <div className="state state-compact">No source health rows available.</div> : null}
        {visible.map((source) => (
          <article key={source.source_key}>
            <div>
              <strong>{source.source_key}</strong>
              <span>
                {source.source_type} · {formatInteger(source.records_seen)} records
              </span>
              <span>{source.message}</span>
            </div>
            <span className={statusClass(source.status)}>{source.status}</span>
          </article>
        ))}
      </div>
      <footer className="lifecycle-panel-footer">
        <span>{sourceHealthSummaryLabel(sourceHealth)}</span>
      </footer>
    </section>
  );
}

function PromotionGatesPanel({ gates }: { gates: ModelPromotionGatesResponse }): ReactElement {
  const baselineGate = gates.gates.find((gate) => gate.code === "baseline_log_loss_lift");
  return (
    <section className="dashboard-panel command-panel lifecycle-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Promotion gates</span>
          <h2>Promotion Gates</h2>
        </div>
        <span className={gateStatusClass(gates.status === "passed" ? "passed" : gates.status)}>
          {baselineLabel(gates.status)}
        </span>
      </div>
      <section className="quality-grid">
        <article>
          <span>Passed</span>
          <strong>{formatInteger(gates.summary.gates_passed)}</strong>
        </article>
        <article>
          <span>Warning</span>
          <strong>{formatInteger(gates.summary.gates_warning)}</strong>
        </article>
        <article>
          <span>Blocked</span>
          <strong>{formatInteger(gates.summary.gates_blocked)}</strong>
        </article>
        <article>
          <span>Required Elo lift</span>
          <strong>{gates.summary.required_log_loss_lift_pct.toFixed(1)}%</strong>
        </article>
      </section>
      <p className="section-copy">
        {formatInteger(gates.summary.gates_passed)} passed / {formatInteger(gates.summary.gates_warning)} warning /{" "}
        {formatInteger(gates.summary.gates_blocked)} blocked · best model {gates.summary.best_model_key ?? "n/a"}
      </p>
      {baselineGate?.status === "blocked" ? (
        <div className="ops-note ops-note-warning command-mismatch">
          <strong>Active model underperforms baseline</strong>
          <span>{baselineGate.message}</span>
          <small>{baselineGate.decision_impact}</small>
        </div>
      ) : null}
      <div className="data-health-list">
        {gates.gates.map((gate) => (
          <article key={gate.code}>
            <div>
              <strong>{baselineLabel(gate.code)}</strong>
              <span>{gate.message}</span>
              <span>{gate.decision_impact}</span>
            </div>
            <span className={gateStatusClass(gate.status)}>{gate.status}</span>
          </article>
        ))}
      </div>
    </section>
  );
}

function PublicationEvidencePanel({
  memo,
  auditPack,
  thesisTracker
}: {
  memo: ModelPublicationMemoResponse | null;
  auditPack: PredictionAuditPackResponse | null;
  thesisTracker: ModelThesisTrackerResponse;
}): ReactElement {
  return (
    <section className="dashboard-panel command-panel lifecycle-panel">
      <div className="panel-heading lifecycle-heading">
        <div>
          <span>Evidence</span>
          <h2>Publication Evidence</h2>
        </div>
        <strong>{thesisTracker.evidence_status}</strong>
      </div>
      <div className="data-health-list">
        <article>
          <div>
            <strong>Latest publication memo</strong>
            <span>{memo ? memo.decision_hinge : "No latest run for publication memo lookup."}</span>
            <span>{memo ? `recommendation ${baselineLabel(memo.recommendation)}` : "recommendation n/a"}</span>
          </div>
          <span className={evidenceStatusClass(memo?.evidence_status ?? "missing")}>
            {memo?.evidence_status ?? "missing"}
          </span>
        </article>
        <article>
          <div>
            <strong>Prediction audit pack</strong>
            <span>
              {auditPack
                ? `${formatInteger(auditPack.unresolved_critical_issue_count)} unresolved critical issue(s)`
                : "No latest run for audit-pack lookup."}
            </span>
            <span>{auditPack ? `readiness ${baselineLabel(auditPack.readiness_label)}` : "readiness n/a"}</span>
          </div>
          <span className={evidenceStatusClass(auditPack?.evidence_status ?? "missing")}>
            {auditPack?.evidence_status ?? "missing"}
          </span>
        </article>
        <article>
          <div>
            <strong>Model thesis tracker</strong>
            <span>
              {formatInteger(thesisTracker.summary.covered_components.length)} covered /{" "}
              {formatInteger(thesisTracker.summary.missing_components.length)} missing components
            </span>
            <span>{formatInteger(thesisTracker.summary.kill_criteria_breaches)} kill criteria breach(es)</span>
          </div>
          <span className={evidenceStatusClass(thesisTracker.evidence_status)}>
            {thesisTracker.evidence_status}
          </span>
        </article>
      </div>
    </section>
  );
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
        {warnings.map((warning, index) => (
          <article className={`command-alert command-alert-${warning.severity}`} key={`${warning.code}-${index}`}>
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
  const [lifecycle, setLifecycle] = useState<LifecycleData | null>(null);
  const [error, setError] = useState<unknown | null>(null);

  useEffect(() => {
    let alive = true;
    async function loadCommandCenter(): Promise<void> {
      const summary = await fetchModelSummary();
      if (!alive) {
        return;
      }
      setData(summary);
      const latestRunId = summary.latest_run?.run_id ?? null;
      const [
        artifacts,
        featureImportance,
        drift,
        performance,
        promotionGates,
        publicationMemo,
        auditPack,
        thesisTracker,
        sourceHealth,
        simulation
      ] = await Promise.all([
        fetchModelArtifacts(),
        fetchModelFeatureImportance(),
        fetchModelDrift(),
        fetchModelPerformance(),
        fetchModelPromotionGates(),
        latestRunId ? fetchPublicationMemo(latestRunId) : Promise.resolve(null),
        latestRunId ? fetchPredictionAuditPack(latestRunId) : Promise.resolve(null),
        fetchModelThesisTracker(),
        fetchSourceHealth(),
        summary.tournament
          ? fetchTournamentSimulation(summary.tournament.id, 1000)
          : Promise.resolve(null)
      ]);
      if (alive) {
        setLifecycle({
          artifacts,
          featureImportance,
          drift,
          performance,
          promotionGates,
          publicationMemo,
          auditPack,
          thesisTracker,
          sourceHealth,
          simulation
        });
      }
    }
    loadCommandCenter()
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
  const distribution = data.prediction_distribution;
  const mismatch = data.calibration_mismatch;
  const activeArtifact = lifecycle ? latestPromotedArtifact(lifecycle.artifacts.artifacts) : null;
  const actionWarnings = [
    ...data.warnings,
    ...(lifecycle?.performance.warnings ?? [])
  ];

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
        <a href="/jobs">Jobs</a>
      </section>

      <section className="kpi-grid command-kpis command-kpis-v2">
        <div className="kpi-featured">
          <span>Latest run</span>
          <strong>{latestRun?.model_version ?? "No run"}</strong>
          <small>{latestRun?.run_id ?? "Run predictions to start tournament ops"}</small>
        </div>
        <div>
          <span>Current tournament slate</span>
          <strong>{formatPercent(coverage.coverage_rate)}</strong>
          <small>{formatInteger(distribution.scheduled_prediction_count)} current predictions</small>
        </div>
        <div>
          <span>Calibration mismatch</span>
          <strong>{mismatch.is_mismatch ? "Review" : "Aligned"}</strong>
          <small>{mismatch.latest_trained_calibration ?? "No trained calibration"}</small>
        </div>
        <div>
          <span>Active artifact</span>
          <strong>{activeArtifact ? shortVersion(activeArtifact.model_version) : "Loading"}</strong>
          <small>{activeArtifact?.model_key ?? "registry lookup"}</small>
        </div>
      </section>

      <section className="dashboard-two-col lifecycle-grid">
        {lifecycle ? (
          <>
            <ArtifactRegistryPanel artifacts={lifecycle.artifacts.artifacts} />
            <FeatureImportancePanel features={lifecycle.featureImportance.features} />
            <DriftMonitorPanel drift={lifecycle.drift} />
            <PromotionGatesPanel gates={lifecycle.promotionGates} />
            <PublicationEvidencePanel
              memo={lifecycle.publicationMemo}
              auditPack={lifecycle.auditPack}
              thesisTracker={lifecycle.thesisTracker}
            />
            <TournamentSimulationPanel simulation={lifecycle.simulation} />
            <SourceHealthPanel sourceHealth={lifecycle.sourceHealth} />
          </>
        ) : (
          <section className="dashboard-panel command-panel lifecycle-panel lifecycle-loading">
            <div className="state state-compact">Loading lifecycle operations...</div>
          </section>
        )}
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
          <WarningsPanel warnings={actionWarnings} />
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
          <span>Avg top probability</span>
          <strong>{distribution.average_top_probability === null ? "n/a" : formatPercent(distribution.average_top_probability)}</strong>
        </div>
        <div>
          <span>Confidence mix</span>
          <strong>{confidenceMixLabel(distribution.confidence_counts)}</strong>
        </div>
        <div>
          <span>Duplicate current rows</span>
          <strong>{formatInteger(distribution.duplicate_current_prediction_count)}</strong>
        </div>
        <div>
          <span>Started</span>
          <strong>{latestRun ? formatDateTime(latestRun.started_at) : "n/a"}</strong>
        </div>
      </section>
    </main>
  );
}
