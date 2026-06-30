"use client";

import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import {
  fetchEndpointStatus,
  fetchMatchDetail,
  fetchMatchPrediction,
  fetchMatchPredictionHistory,
  type DataQualityWarning,
  type EndpointStatus,
  type LineupStarter,
  type MatchDetail,
  type MatchPredictionHistoryResponse,
  type MatchPredictionDetail,
  type PlayerImpact,
  type PredictionComponent
} from "@/lib/api";

type MatchDetailState = {
  match: MatchDetail;
  prediction: MatchPredictionDetail | null;
  predictionHistory: MatchPredictionHistoryResponse | null;
  postmortemStatus: EndpointStatus | null;
};

function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

function formatMoney(value: number | null): string {
  if (value === null) {
    return "Missing";
  }
  return `€${(value / 1_000_000).toFixed(1)}M`;
}

function formatSignedMoney(value: number): string {
  const sign = value > 0 ? "" : value < 0 ? "-" : "";
  return `${sign}${formatMoney(Math.abs(value))}`;
}

function formatSignedDecimal(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(2)}`;
}

function formatSignedPercent(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(1)}%`;
}

function formatSignedPercentagePoints(value: number): string {
  const sign = value > 0 ? "+" : "";
  return `${sign}${(value * 100).toFixed(1)}pp`;
}

function predictionClassLabel(value: "H" | "D" | "A"): string {
  return {
    H: "Home win",
    D: "Draw",
    A: "Away win"
  }[value];
}

function readinessLabel(value: MatchPredictionDetail["publication_readiness"]): string {
  return value.replaceAll("_", " ");
}

function readinessStatusClass(value: MatchPredictionDetail["publication_readiness"]): string {
  if (value === "ready_to_publish") {
    return "status status-healthy";
  }
  if (value === "blocked") {
    return "status status-broken";
  }
  return "status status-warning";
}

function componentLabel(component: PredictionComponent): string {
  return {
    elo: "Elo baseline",
    poisson_score_model: "Poisson score model",
    chemistry: "Chemistry",
    matchup: "Face-to-face matchup",
    blend: "Blend"
  }[component.component_name] ?? component.component_name;
}

function componentImpactLabel(component: PredictionComponent): string {
  return `Impact H ${formatSignedPercentagePoints(component.impact_home)} / D ${formatSignedPercentagePoints(component.impact_draw)} / A ${formatSignedPercentagePoints(component.impact_away)}`;
}

function componentLiftLabel(component: PredictionComponent): string {
  const rawLift = component.details.validated_lift;
  if (!rawLift || typeof rawLift !== "object") {
    return "Validated lift pending";
  }
  const lift = rawLift as Record<string, unknown>;
  if (lift.status !== "measured") {
    return "Validated lift pending";
  }
  const logLossLift = typeof lift.log_loss_lift === "number" ? lift.log_loss_lift : null;
  if (logLossLift === null) {
    return "Validated lift measured";
  }
  return `Validated lift ${formatSignedPercentagePoints(logLossLift)} log loss`;
}

function warningLabel(warning: DataQualityWarning): string {
  return warning.team_id ? `${warning.code} · ${warning.team_id}` : warning.code;
}

function FeatureCell({ label, value }: { label: string; value: string }): ReactElement {
  return (
    <div>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function EndpointStatusPanel({
  title,
  status,
  description
}: {
  title: string;
  status: EndpointStatus | null;
  description: string;
}): ReactElement {
  return (
    <section className="endpoint-panel" aria-label={title}>
      <div>
        <span>{title}</span>
        <strong>{status?.label ?? "Endpoint status unknown"}</strong>
      </div>
      <p>{description}</p>
      {status ? <code>{status.path}</code> : null}
    </section>
  );
}

function LineupTeamCard({
  title,
  lineup
}: {
  title: string;
  lineup: MatchDetail["lineup"]["home"];
}): ReactElement {
  return (
    <article className="lineup-team">
      <header>
        <div>
          <span>{title}</span>
          <strong>{lineup.formation ?? "No formation"}</strong>
        </div>
        <span className={`status status-${lineup.status}`}>{lineup.status}</span>
      </header>
      <div className="lineup-team-metrics">
        <span>Certainty {formatPercent(lineup.lineup_certainty)}</span>
        <span>XI value {formatMoney(lineup.expected_xi_value)}</span>
        <span>Missing values {lineup.expected_missing_value}</span>
      </div>
      {lineup.starters.length > 0 ? (
        <table className="lineup-table">
          <thead>
            <tr>
              <th>Player</th>
              <th>Pos</th>
              <th>Score</th>
              <th>Value</th>
            </tr>
          </thead>
          <tbody>
            {lineup.starters.map((starter) => (
              <LineupStarterRow key={starter.player_id} starter={starter} />
            ))}
          </tbody>
        </table>
      ) : (
        <div className="state state-compact">No eligible XI stored</div>
      )}
    </article>
  );
}

function LineupStarterRow({ starter }: { starter: LineupStarter }): ReactElement {
  return (
    <tr>
      <td>{starter.player_name}</td>
      <td>{starter.assigned_position}</td>
      <td>{formatPercent(starter.start_score)}</td>
      <td className={starter.market_value_missing ? "cell-warning" : ""}>
        {formatMoney(starter.market_value)}
      </td>
    </tr>
  );
}

function WarningList({
  warnings,
  label = "Lineup data quality warnings"
}: {
  warnings: DataQualityWarning[];
  label?: string;
}): ReactElement | null {
  if (warnings.length === 0) {
    return null;
  }
  return (
    <section className="warning-list" aria-label={label}>
      {warnings.map((warning, index) => (
        <article key={`${warning.code}-${warning.team_id ?? "match"}-${index}`}>
          <strong>{warningLabel(warning)}</strong>
          <span>{warning.message}</span>
        </article>
      ))}
    </section>
  );
}

function ChemistryMatchupSection({ match }: { match: MatchDetail }): ReactElement {
  const chemistry = match.chemistry.features;
  const matchups = match.matchups.features;
  const warnings = [...match.chemistry.warnings, ...match.matchups.warnings];
  return (
    <section className="lineup-section" aria-label="Chemistry and matchup">
      <header className="section-heading">
        <div>
          <p className="section-label">Stage 5 layer</p>
          <h2>Chemistry + Matchup</h2>
        </div>
        <div className="status-pair">
          <span className={`status status-${match.chemistry.status}`}>{match.chemistry.status}</span>
          <span className={`status status-${match.matchups.status}`}>{match.matchups.status}</span>
        </div>
      </header>

      <section className="detail-grid lineup-feature-grid" aria-label="Chemistry features">
        <FeatureCell
          label="Overall chemistry diff"
          value={formatSignedDecimal(chemistry.lineup_chemistry_diff ?? 0)}
        />
        <FeatureCell
          label="Defensive chemistry"
          value={formatSignedDecimal(chemistry.defensive_chemistry_diff ?? 0)}
        />
        <FeatureCell
          label="Midfield chemistry"
          value={formatSignedDecimal(chemistry.midfield_chemistry_diff ?? 0)}
        />
        <FeatureCell
          label="Attacking chemistry"
          value={formatSignedDecimal(chemistry.attacking_chemistry_diff ?? 0)}
        />
        <FeatureCell
          label="Central spine continuity"
          value={formatSignedDecimal(chemistry.central_spine_continuity_diff ?? 0)}
        />
        <FeatureCell
          label="Formation stability"
          value={formatSignedDecimal(chemistry.formation_stability_diff ?? 0)}
        />
      </section>

      <section className="detail-grid lineup-feature-grid" aria-label="Matchup features">
        <FeatureCell
          label="Left-side matchup"
          value={formatSignedDecimal(matchups.left_side_matchup ?? 0)}
        />
        <FeatureCell
          label="Right-side matchup"
          value={formatSignedDecimal(matchups.right_side_matchup ?? 0)}
        />
        <FeatureCell
          label="Central matchup"
          value={formatSignedDecimal(matchups.central_matchup ?? 0)}
        />
        <FeatureCell
          label="Aerial matchup"
          value={formatSignedDecimal(matchups.aerial_matchup ?? 0)}
        />
        <FeatureCell
          label="Set-piece matchup"
          value={formatSignedDecimal(matchups.set_piece_matchup ?? 0)}
        />
        <FeatureCell
          label="Transition matchup"
          value={formatSignedDecimal(matchups.transition_matchup ?? 0)}
        />
      </section>

      <WarningList warnings={warnings} label="Chemistry and matchup data quality warnings" />
    </section>
  );
}

function PlayerImpactTable({ impacts }: { impacts: PlayerImpact[] }): ReactElement | null {
  if (impacts.length === 0) {
    return null;
  }
  return (
    <section className="table-wrap lineup-impact" aria-label="Player impact table">
      <table>
        <thead>
          <tr>
            <th>Player</th>
            <th>Side</th>
            <th>Pos</th>
            <th>Value</th>
            <th>Share</th>
            <th>Impact</th>
          </tr>
        </thead>
        <tbody>
          {impacts.map((impact) => (
            <tr key={`${impact.side}-${impact.player_id}`}>
              <td>{impact.player_name}</td>
              <td>{impact.side}</td>
              <td>{impact.position_group}</td>
              <td>{formatMoney(impact.market_value)}</td>
              <td>{formatPercent(impact.xi_value_share)}</td>
              <td>{impact.impact_label}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function RawCalibratedSection({
  prediction
}: {
  prediction: MatchPredictionDetail;
}): ReactElement {
  return (
    <section className="lineup-section" aria-label="Raw vs calibrated probabilities">
      <header className="section-heading">
        <div>
          <p className="section-label">Probability layer</p>
          <h2>Raw vs Calibrated</h2>
        </div>
        <span className={`status status-${prediction.is_calibrated ? "available" : "warning"}`}>
          {prediction.is_calibrated ? "calibrated" : "uncalibrated"}
        </span>
      </header>
      <section className="detail-grid lineup-feature-grid">
        <FeatureCell label="Raw model probabilities" value="Stored in component cards" />
        <FeatureCell
          label="Current displayed probabilities"
          value={`${formatPercent(prediction.p_home)} / ${formatPercent(prediction.p_draw)} / ${formatPercent(prediction.p_away)}`}
        />
        <FeatureCell label="Calibration version" value={prediction.calibration_version} />
        <FeatureCell
          label="Calibration adjustment"
          value={prediction.is_calibrated ? "Applied" : "Not applied"}
        />
      </section>
    </section>
  );
}

function ProbabilityMovementSection({
  history
}: {
  history: MatchPredictionHistoryResponse | null;
}): ReactElement {
  const movement = history?.movement ?? null;
  return (
    <section className="lineup-section movement-section" aria-label="Probability Movement">
      <header className="section-heading">
        <div>
          <p className="section-label">Prediction movement</p>
          <h2>Probability Movement</h2>
        </div>
        <span className={`status status-${movement ? "warning" : "available"}`}>
          {movement?.review_label ?? "No prior snapshot"}
        </span>
      </header>

      {movement ? (
        <>
          <p className="detail-copy">{movement.review_reason}</p>
          <section className="detail-grid lineup-feature-grid movement-deltas">
            <FeatureCell label="Home movement" value={formatSignedPercent(movement.delta_home)} />
            <FeatureCell label="Draw movement" value={formatSignedPercent(movement.delta_draw)} />
            <FeatureCell label="Away movement" value={formatSignedPercent(movement.delta_away)} />
            <FeatureCell label="Snapshots reviewed" value={String(history?.snapshots.length ?? 0)} />
          </section>
          <div className="movement-driver-list">
            {movement.drivers.map((driver) => (
              <article key={driver}>{driver}</article>
            ))}
          </div>
        </>
      ) : (
        <p className="detail-copy">
          Previous prediction snapshots will appear here after the model runs more than once for this match.
        </p>
      )}
    </section>
  );
}

function PredictionReadinessSection({
  prediction
}: {
  prediction: MatchPredictionDetail;
}): ReactElement {
  const whyUncertain = prediction.why_uncertain;
  const whatWouldChange = prediction.what_would_change_this;
  return (
    <section className="lineup-section" aria-label="Prediction readiness">
      <header className="section-heading">
        <div>
          <p className="section-label">Publication gate</p>
          <h2>Prediction Readiness</h2>
        </div>
        <span className={readinessStatusClass(prediction.publication_readiness)}>
          {readinessLabel(prediction.publication_readiness)}
        </span>
      </header>

      <section className="detail-grid lineup-feature-grid">
        <FeatureCell label="Readiness" value={readinessLabel(prediction.publication_readiness)} />
        <FeatureCell label="Warnings" value={String(prediction.warnings.length)} />
        <FeatureCell label="Uncertainty notes" value={String(whyUncertain.length)} />
        <FeatureCell label="Change triggers" value={String(whatWouldChange.length)} />
      </section>

      <WarningList warnings={prediction.warnings} label="Prediction readiness warnings" />

      {whyUncertain.length > 0 || whatWouldChange.length > 0 ? (
        <section className="warning-list" aria-label="Prediction readiness caveats">
          {whyUncertain.length > 0 ? (
            <article>
              <strong>Why uncertain</strong>
              {whyUncertain.map((item) => (
                <span key={item}>{item}</span>
              ))}
            </article>
          ) : null}
          {whatWouldChange.length > 0 ? (
            <article>
              <strong>What would change this</strong>
              {whatWouldChange.map((item) => (
                <span key={item}>{item}</span>
              ))}
            </article>
          ) : null}
        </section>
      ) : null}
    </section>
  );
}

function TournamentContextSection({ match }: { match: MatchDetail }): ReactElement {
  return (
    <section className="lineup-section" aria-label="Tournament context">
      <header className="section-heading">
        <div>
          <p className="section-label">Competition layer</p>
          <h2>Tournament Context</h2>
        </div>
        <a href={`/tournaments/${match.competition.id}`}>Open tournament</a>
      </header>
      <section className="detail-grid lineup-feature-grid">
        <FeatureCell label="Competition" value={match.competition.name} />
        <FeatureCell label="Season" value={match.season} />
        <FeatureCell
          label="Stage / round"
          value={[match.stage, match.round].filter(Boolean).join(" / ") || "Unassigned"}
        />
        <FeatureCell label="Venue" value={match.neutral_site.venue_name ?? "Unknown venue" } />
        <FeatureCell label="Venue type" value={match.neutral_site.venue_type} />
        <FeatureCell
          label="Neutral site"
          value={match.neutral_site.is_neutral_site ? "Yes" : "No"}
        />
      </section>
    </section>
  );
}

function ModelAuditSection({
  prediction
}: {
  prediction: MatchPredictionDetail;
}): ReactElement {
  return (
    <section className="lineup-section" aria-label="Model audit">
      <header className="section-heading">
        <div>
          <p className="section-label">Traceability</p>
          <h2>Model Audit</h2>
        </div>
        <span className={`status status-${prediction.status}`}>{prediction.status}</span>
      </header>
      <section className="detail-grid lineup-feature-grid">
        <FeatureCell label="Prediction run" value={prediction.prediction_run_id} />
        <FeatureCell label="Model version" value={prediction.model_version} />
        <FeatureCell label="Feature version" value={prediction.feature_version} />
        <FeatureCell label="Calibration version" value={prediction.calibration_version} />
        <FeatureCell label="Predicted at" value={new Date(prediction.predicted_at).toLocaleString()} />
        <FeatureCell label="Entropy" value={prediction.entropy.toFixed(2)} />
      </section>
    </section>
  );
}

function PostMatchReviewSection({
  match,
  prediction,
  status
}: {
  match: MatchDetail;
  prediction: MatchPredictionDetail | null;
  status: EndpointStatus | null;
}): ReactElement {
  if (match.result.target_wdl === null) {
    return (
      <section className="lineup-section" aria-label="Post-match review">
        <header className="section-heading">
          <div>
            <p className="section-label">Evaluation</p>
            <h2>Post-match Review</h2>
          </div>
          <span className="status status-scheduled">Pending kickoff</span>
        </header>
        <p className="detail-copy">Scored review appears after the final result is stored.</p>
      </section>
    );
  }

  return (
    <section className="lineup-section" aria-label="Post-match review">
      <header className="section-heading">
        <div>
          <p className="section-label">Evaluation</p>
          <h2>Post-match Review</h2>
        </div>
        <span className="status status-final">final</span>
      </header>
      <section className="detail-grid lineup-feature-grid">
        <FeatureCell label="Actual target" value={match.result.target_wdl} />
        <FeatureCell
          label="Predicted target"
          value={prediction ? prediction.predicted_class : "No prediction"}
        />
        <FeatureCell
          label="Final score"
          value={`${match.result.home_score_ft ?? "-"}-${match.result.away_score_ft ?? "-"}`}
        />
      </section>
      <EndpointStatusPanel
        title="Post-match scoring endpoint"
        status={status}
        description="Detailed log-loss, Brier, and failure-reason review needs the postmortem API."
      />
    </section>
  );
}

function LineupSection({ match }: { match: MatchDetail }): ReactElement {
  const features = match.lineup.features;
  return (
    <section className="lineup-section" aria-label="Lineups">
      <header className="section-heading">
        <div>
          <p className="section-label">Player layer</p>
          <h2>Lineups</h2>
        </div>
        <span className={`status status-${match.lineup.status}`}>{match.lineup.status}</span>
      </header>

      <section className="detail-grid lineup-feature-grid" aria-label="XI value features">
        <FeatureCell label="XI value diff" value={formatSignedMoney(features.xi_value_diff ?? 0)} />
        <FeatureCell
          label="Attack vs defense"
          value={formatSignedMoney(features.attack_value_vs_defense_diff ?? 0)}
        />
        <FeatureCell
          label="Midfield value diff"
          value={formatSignedMoney(features.midfield_value_diff ?? 0)}
        />
        <FeatureCell label="GK value diff" value={formatSignedMoney(features.gk_value_diff ?? 0)} />
        <FeatureCell
          label="Home missing values"
          value={String(features.expected_missing_value_home ?? 0)}
        />
        <FeatureCell
          label="Away missing values"
          value={String(features.expected_missing_value_away ?? 0)}
        />
        <FeatureCell
          label="Home lineup certainty"
          value={formatPercent(features.lineup_certainty_home ?? 0)}
        />
        <FeatureCell
          label="Away lineup certainty"
          value={formatPercent(features.lineup_certainty_away ?? 0)}
        />
      </section>

      <WarningList warnings={match.lineup.warnings} />

      <section className="lineup-grid" aria-label="Expected XI">
        <LineupTeamCard title={match.home_team.name} lineup={match.lineup.home} />
        <LineupTeamCard title={match.away_team.name} lineup={match.lineup.away} />
      </section>

      <PlayerImpactTable impacts={match.lineup.player_impacts} />
    </section>
  );
}

export function MatchDetailView({ matchId }: { matchId: string }): ReactElement {
  const [data, setData] = useState<MatchDetailState | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    setError(null);

    Promise.all([
      fetchMatchDetail(matchId),
      fetchMatchPrediction(matchId),
      fetchMatchPredictionHistory(matchId).catch(() => null),
      fetchEndpointStatus(`/api/matches/${matchId}/postmortem`).catch(() => null)
    ])
      .then(([match, prediction, predictionHistory, postmortemStatus]) => {
        if (alive) {
          setData({ match, prediction, predictionHistory, postmortemStatus });
        }
      })
      .catch((apiError: Error) => {
        if (alive) {
          setError(apiError.message);
          setData(null);
        }
      });
    return () => {
      alive = false;
    };
  }, [matchId]);

  if (error) {
    return (
      <main className="model-shell">
        <div className="state state-error">
          <strong>Could not load match</strong>
          <span>{error}</span>
        </div>
      </main>
    );
  }

  if (!data) {
    return (
      <main className="model-shell">
        <div className="state">Loading match...</div>
      </main>
    );
  }

  const { match, prediction, predictionHistory, postmortemStatus } = data;

  return (
    <main className="model-shell">
      <header className="model-header">
        <div>
          <p className="section-label">Match</p>
          <h1>
            {match.home_team.name} vs {match.away_team.name}
          </h1>
        </div>
      </header>
      <section className="detail-grid">
        <div>
          <span>Competition</span>
          <strong>{match.competition.name}</strong>
        </div>
        <div>
          <span>Status</span>
          <strong>{match.status}</strong>
        </div>
        <div>
          <span>Kickoff</span>
          <strong>{new Date(match.kickoff_at).toLocaleString()}</strong>
        </div>
        <div>
          <span>Result/Target</span>
          <strong>
            {match.result.target_wdl ?? "Pending"}
            {match.result.home_score_ft !== null && match.result.away_score_ft !== null
              ? ` (${match.result.home_score_ft}-${match.result.away_score_ft})`
              : ""}
          </strong>
        </div>
      </section>

      {prediction ? (
        <>
          <section className="prediction-summary" aria-label="Prediction probability summary">
            <div className="probability-card probability-card-primary">
              <span>{match.home_team.name}</span>
              <strong>{formatPercent(prediction.p_home)}</strong>
              <small>Home win</small>
            </div>
            <div className="probability-card">
              <span>Draw</span>
              <strong>{formatPercent(prediction.p_draw)}</strong>
              <small>Regulation draw</small>
            </div>
            <div className="probability-card">
              <span>{match.away_team.name}</span>
              <strong>{formatPercent(prediction.p_away)}</strong>
              <small>Away win</small>
            </div>
          </section>

          <section className="detail-grid prediction-audit" aria-label="Prediction audit">
            <div>
              <span>Predicted result</span>
              <strong>{predictionClassLabel(prediction.predicted_class)}</strong>
            </div>
            <div>
              <span>Confidence</span>
              <strong>{prediction.confidence}</strong>
            </div>
            <div>
              <span>Model version</span>
              <strong>{prediction.model_version}</strong>
            </div>
            <div>
              <span>Calibration version</span>
              <strong>{prediction.calibration_version}</strong>
            </div>
          </section>

          <PredictionReadinessSection prediction={prediction} />
          <section className="component-grid" aria-label="Prediction components">
            {prediction.components.map((component) => (
              <article className="component-card" key={component.id}>
                <header>
                  <span>{componentLabel(component)}</span>
                  <strong>Weight {formatPercent(component.weight)}</strong>
                </header>
                <div className="component-probabilities">
                  <span>H {formatPercent(component.p_home)}</span>
                  <span>D {formatPercent(component.p_draw)}</span>
                  <span>A {formatPercent(component.p_away)}</span>
                </div>
                <div className="component-probabilities component-impact">
                  <span>{componentImpactLabel(component)}</span>
                </div>
                <small className="component-lift">{componentLiftLabel(component)}</small>
                <p>{component.summary}</p>
              </article>
            ))}
          </section>
          <RawCalibratedSection prediction={prediction} />
          <ProbabilityMovementSection history={predictionHistory} />
          <ModelAuditSection prediction={prediction} />
        </>
      ) : (
        <section className="prediction-empty" aria-label="Prediction unavailable">
          <strong>Prediction unavailable</strong>
          <span>No stored prediction snapshot exists for this match yet.</span>
        </section>
      )}

      <LineupSection match={match} />
      <ChemistryMatchupSection match={match} />
      <TournamentContextSection match={match} />
      <PostMatchReviewSection
        match={match}
        prediction={prediction}
        status={postmortemStatus}
      />
    </main>
  );
}
