from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.api.model import calibration_mismatch, latest_prediction_run, metric_comparison
from app.api.publication_evidence import (
    build_audit_pack,
    build_model_thesis_tracker,
    build_publication_memo,
    build_risk_register,
    build_tournament_catalysts,
    fresh_artifact_source_lineage_ready,
    latest_publication_run,
)
from app.db import get_db
from app.models import (
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    ModelArtifact,
    PredictionComponent,
    Team,
)
from app.schemas import (
    MetricComparisonRow,
    ModelPromotionGate,
    ModelPromotionGatesResponse,
    ModelPromotionGatesSummary,
    ModelWarning,
)
from app.training.lightgbm_quarantine import (
    LIGHTGBM_QUARANTINE_MODEL_KEYS,
    decide_lightgbm_quarantine,
)
from wc26.evaluation.metrics import ProbabilityTriplet, log_loss, multiclass_brier_score

router = APIRouter(tags=["model"])

REQUIRED_LOG_LOSS_LIFT = 0.015
REQUIRED_LOG_LOSS_LIFT_PCT = 1.5
MIN_SEGMENT_TOTAL_SAMPLE_COUNT = 20
MIN_SEGMENT_BUCKET_SAMPLE_COUNT = 3
SEGMENT_MAX_OBSERVATIONS = 1000
REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT = -1.0
SEGMENT_CAVEAT_LOG_LOSS_LIFT_PCT = 0.0
SEGMENT_BASELINE_COMPONENT = "elo"
SEGMENT_DIMENSIONS = (
    "confederation",
    "favorite_underdog",
    "venue_type",
    "lineup_certainty",
    "group_match_number",
)
FIFA_COUNTRY_CONFEDERATIONS = {
    "ALG": "CAF",
    "ARG": "CONMEBOL",
    "AUS": "AFC",
    "AUT": "UEFA",
    "BEL": "UEFA",
    "BIH": "UEFA",
    "BRA": "CONMEBOL",
    "CAN": "CONCACAF",
    "CHN": "AFC",
    "CIV": "CAF",
    "COD": "CAF",
    "COL": "CONMEBOL",
    "CPV": "CAF",
    "CRO": "UEFA",
    "CUW": "CONCACAF",
    "CZE": "UEFA",
    "ECU": "CONMEBOL",
    "EGY": "CAF",
    "ENG": "UEFA",
    "ESP": "UEFA",
    "FRA": "UEFA",
    "GER": "UEFA",
    "GHA": "CAF",
    "HAI": "CONCACAF",
    "IRN": "AFC",
    "IRQ": "AFC",
    "JOR": "AFC",
    "JPN": "AFC",
    "KOR": "AFC",
    "KSA": "AFC",
    "MAR": "CAF",
    "MEX": "CONCACAF",
    "NED": "UEFA",
    "NOR": "UEFA",
    "NZL": "OFC",
    "PAN": "CONCACAF",
    "PAR": "CONMEBOL",
    "POR": "UEFA",
    "QAT": "AFC",
    "RSA": "CAF",
    "SCO": "UEFA",
    "SEN": "CAF",
    "SUI": "UEFA",
    "SWE": "UEFA",
    "TUN": "CAF",
    "TUR": "UEFA",
    "URU": "CONMEBOL",
    "USA": "CONCACAF",
    "UZB": "AFC",
}


@dataclass(frozen=True)
class SegmentMetric:
    dimension: str
    segment: str
    sample_count: int
    active_log_loss: float
    baseline_log_loss: float
    log_loss_lift_pct: float
    active_brier_score: float
    baseline_brier_score: float


@dataclass(frozen=True)
class SegmentObservation:
    prediction_id: str
    p_home: float
    p_draw: float
    p_away: float
    predicted_class: str
    confidence: str
    result_wdl: str
    log_loss: float
    brier_score: float
    baseline_p_home: float
    baseline_p_draw: float
    baseline_p_away: float
    venue_type: str | None
    venue_country_code: str | None
    home_country_code: str | None
    away_country_code: str | None
    stage: str | None
    round: str | None
    lineup_home_status: str | None
    lineup_away_status: str | None
    lineup_certainty_home: float | None
    lineup_certainty_away: float | None
    match_features_json: dict[str, object] | None


@router.get("/model/promotion-gates", response_model=ModelPromotionGatesResponse)
def get_model_promotion_gates(db: Session = Depends(get_db)) -> ModelPromotionGatesResponse:
    comparison = metric_comparison(db)
    best_model_key = best_model_key_for_log_loss(comparison)
    gates = [
        baseline_log_loss_gate(comparison),
        catastrophic_model_metric_gate(comparison),
        calibration_gate(db),
        segment_regression_gate(db),
        promoted_artifact_gate(db),
        audit_pack_gate(db),
        publication_memo_gate(db),
        source_lineage_gate(db),
        model_thesis_gate(db),
        risk_register_gate(db),
        catalyst_calendar_gate(db),
    ]
    status = "blocked" if any(gate.status == "blocked" for gate in gates) else "passed"
    if status == "passed" and any(gate.status == "warning" for gate in gates):
        status = "warning"
    warnings = [
        ModelWarning(
            severity="critical" if gate.status == "blocked" else "warning",
            code=gate.code,
            message=gate.message,
            metric_name=gate.metric_name,
            metric_value=gate.metric_value,
        )
        for gate in gates
        if gate.status != "passed"
    ]
    return ModelPromotionGatesResponse(
        generated_at=datetime.now(timezone.utc),
        status=status,  # type: ignore[arg-type]
        summary=ModelPromotionGatesSummary(
            gates_passed=sum(1 for gate in gates if gate.status == "passed"),
            gates_warning=sum(1 for gate in gates if gate.status == "warning"),
            gates_blocked=sum(1 for gate in gates if gate.status == "blocked"),
            required_log_loss_lift_pct=REQUIRED_LOG_LOSS_LIFT_PCT,
            best_model_key=best_model_key,
        ),
        gates=gates,
        warnings=warnings,
    )


def baseline_log_loss_gate(comparison: list[MetricComparisonRow]) -> ModelPromotionGate:
    rows = {row.model_key: row for row in comparison}
    active = rows.get("active_model")
    elo = rows.get("elo_only")
    active_log_loss = active.metrics.get("log_loss") if active is not None else None
    elo_log_loss = elo.metrics.get("log_loss") if elo is not None else None
    if active_log_loss is None or elo_log_loss is None:
        return ModelPromotionGate(
            code="baseline_log_loss_lift",
            status="blocked",
            message=(
                "Active model and Elo-only log-loss metrics are required before promotion "
                "can be evaluated."
            ),
            metric_name="log_loss",
            decision_impact="Block model promotion until active-vs-Elo evaluation is available.",
        )
    threshold = round(elo_log_loss * (1.0 - REQUIRED_LOG_LOSS_LIFT), 6)
    if active_log_loss <= threshold:
        return ModelPromotionGate(
            code="baseline_log_loss_lift",
            status="passed",
            message=(
                f"Active model log loss {active_log_loss:.4f} beats Elo-only "
                f"{elo_log_loss:.4f} by at least {REQUIRED_LOG_LOSS_LIFT_PCT:.1f}%."
            ),
            metric_name="log_loss",
            metric_value=active_log_loss,
            threshold=threshold,
            decision_impact="Baseline lift gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="baseline_log_loss_lift",
        status="blocked",
        message=(
            f"Active model log loss {active_log_loss:.4f} does not beat Elo-only "
            f"{elo_log_loss:.4f} by the required {REQUIRED_LOG_LOSS_LIFT_PCT:.1f}%."
        ),
        metric_name="log_loss",
        metric_value=active_log_loss,
        threshold=threshold,
        decision_impact="Block promotion and keep predictions caveated or baseline-backed.",
    )


def catastrophic_model_metric_gate(comparison: list[MetricComparisonRow]) -> ModelPromotionGate:
    rows = {row.model_key: row for row in comparison}
    conservative_log_loss = best_available_log_loss(
        rows,
        ("fixed_elo_poisson", "elo_only", "poisson_dixon_coles_only"),
    )
    feature_blender_log_loss = best_available_log_loss(rows, ("feature_blender_v1",))
    outliers: list[tuple[str, float, str | None]] = []
    for model_key in LIGHTGBM_QUARANTINE_MODEL_KEYS:
        row = rows.get(model_key)
        if row is None:
            continue
        value = row.metrics.get("log_loss")
        if value is None:
            continue
        decision = decide_lightgbm_quarantine(
            lightgbm_log_loss=value,
            conservative_log_loss=conservative_log_loss,
            feature_blender_log_loss=feature_blender_log_loss,
        )
        if decision.quarantined:
            outliers.append((model_key, value, decision.reason))
    if outliers:
        worst_key, worst_value, _reason = max(outliers, key=lambda item: item[1])
        labels = ", ".join(
            f"{model_key} log loss {value:.4f} ({reason})"
            for model_key, value, reason in outliers
        )
        return ModelPromotionGate(
            code="catastrophic_model_metrics",
            status="blocked",
            message=f"Catastrophic model metric outlier(s) block promotion: {labels}.",
            metric_name="log_loss",
            metric_value=worst_value,
            threshold=decide_lightgbm_quarantine(lightgbm_log_loss=0.0).threshold,
            decision_impact=(
                f"Block promotion and quarantine {worst_key} until LightGBM/blender "
                "walk-forward metrics clear conservative baselines."
            ),
        )
    return ModelPromotionGate(
        code="catastrophic_model_metrics",
        status="passed",
        message="LightGBM and blender metric rows are within quarantine bounds.",
        metric_name="log_loss",
        threshold=decide_lightgbm_quarantine(lightgbm_log_loss=0.0).threshold,
        decision_impact="Catastrophic model-metric gate passed for promotion review.",
    )


def best_available_log_loss(
    rows: dict[str, MetricComparisonRow],
    model_keys: tuple[str, ...],
) -> float | None:
    values = [
        row.metrics["log_loss"]
        for model_key in model_keys
        if (row := rows.get(model_key)) is not None and row.metrics.get("log_loss") is not None
    ]
    return min(values) if values else None


def calibration_gate(db: Session) -> ModelPromotionGate:
    mismatch = calibration_mismatch(latest_prediction_run(db), db)
    if mismatch.is_mismatch:
        return ModelPromotionGate(
            code="calibration_current",
            status="blocked",
            message=mismatch.message,
            decision_impact="Block model promotion and prediction publication.",
        )
    if mismatch.latest_trained_calibration is None:
        return ModelPromotionGate(
            code="calibration_current",
            status="blocked",
            message="No trained calibration is available for promotion review.",
            decision_impact="Block promotion until a trained calibration artifact exists.",
        )
    return ModelPromotionGate(
        code="calibration_current",
        status="passed",
        message=mismatch.message,
        decision_impact="Calibration gate passed for promotion review.",
    )


def segment_regression_gate(db: Session) -> ModelPromotionGate:
    observations = segment_observations(db)
    if len(observations) < MIN_SEGMENT_TOTAL_SAMPLE_COUNT:
        return ModelPromotionGate(
            code="segment_regression_guard",
            status="blocked",
            message=(
                f"Need at least {MIN_SEGMENT_TOTAL_SAMPLE_COUNT} recent scored predictions with "
                f"{SEGMENT_BASELINE_COMPONENT} baseline components before segment promotion "
                f"health can be evaluated; found {len(observations)}."
            ),
            metric_name="scored_segment_predictions",
            metric_value=float(len(observations)),
            threshold=float(MIN_SEGMENT_TOTAL_SAMPLE_COUNT),
            decision_impact="Block promotion until segment samples are large enough to compare active model and Elo.",
        )
    segment_metrics = build_segment_metrics(observations)
    qualifying = [
        metric
        for metric in segment_metrics
        if metric.dimension in SEGMENT_DIMENSIONS
        and metric.sample_count >= MIN_SEGMENT_BUCKET_SAMPLE_COUNT
    ]
    missing_dimensions = [
        dimension
        for dimension in SEGMENT_DIMENSIONS
        if not any(metric.dimension == dimension for metric in qualifying)
    ]
    underpowered = [
        metric
        for metric in segment_metrics
        if metric.dimension in SEGMENT_DIMENSIONS
        and metric.sample_count < MIN_SEGMENT_BUCKET_SAMPLE_COUNT
    ]
    material_regressions = [
        metric
        for metric in qualifying
        if metric.log_loss_lift_pct < REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT
    ]
    caveated_regressions = [
        metric
        for metric in qualifying
        if REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT
        <= metric.log_loss_lift_pct
        < SEGMENT_CAVEAT_LOG_LOSS_LIFT_PCT
    ]
    if missing_dimensions or material_regressions:
        reasons: list[str] = []
        if missing_dimensions:
            reasons.append(f"missing dimensions: {', '.join(missing_dimensions)}")
        if material_regressions:
            labels = ", ".join(
                f"{metric.dimension}:{metric.segment} {metric.log_loss_lift_pct:.2f}%"
                for metric in material_regressions[:4]
            )
            suffix = (
                ""
                if len(material_regressions) <= 4
                else f", +{len(material_regressions) - 4} more"
            )
            reasons.append(
                "material segment regressions beyond the PRD tolerance "
                f"({REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT:.1f}% floor): {labels}{suffix}"
            )
        worst_lift = min((metric.log_loss_lift_pct for metric in qualifying), default=None)
        return ModelPromotionGate(
            code="segment_regression_guard",
            status="blocked",
            message="Segment promotion health is not ready: " + "; ".join(reasons) + ".",
            metric_name="segment_min_log_loss_lift_pct",
            metric_value=worst_lift,
            threshold=REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT,
            decision_impact=(
                "Block promotion, demote the advanced candidate for affected segments, "
                "or switch affected publications to Elo-backed caveated output until "
                "walk-forward evidence clears the regression."
            ),
        )
    if caveated_regressions or underpowered:
        reasons = []
        if caveated_regressions:
            labels = ", ".join(
                f"{metric.dimension}:{metric.segment} {metric.log_loss_lift_pct:.2f}%"
                for metric in caveated_regressions[:4]
            )
            suffix = (
                ""
                if len(caveated_regressions) <= 4
                else f", +{len(caveated_regressions) - 4} more"
            )
            reasons.append(
                "non-material segment softness within the PRD tolerance: "
                f"{labels}{suffix}"
            )
        if underpowered:
            labels = ", ".join(
                f"{metric.dimension}:{metric.segment} n={metric.sample_count}"
                for metric in underpowered[:4]
            )
            suffix = "" if len(underpowered) <= 4 else f", +{len(underpowered) - 4} more"
            reasons.append(
                f"underpowered PRD buckets below n={MIN_SEGMENT_BUCKET_SAMPLE_COUNT}: "
                f"{labels}{suffix}"
            )
        worst_lift = min((metric.log_loss_lift_pct for metric in qualifying), default=None)
        return ModelPromotionGate(
            code="segment_regression_guard",
            status="warning",
            message="Segment promotion health is caveated: " + "; ".join(reasons) + ".",
            metric_name="segment_min_log_loss_lift_pct",
            metric_value=worst_lift,
            threshold=REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT,
            decision_impact=(
                "Promotion is not blocked by material segment regression, but publish "
                "with caveats and keep segment monitoring active."
            ),
        )
    worst_segment = min(qualifying, key=lambda metric: metric.log_loss_lift_pct)
    if qualifying:
        return ModelPromotionGate(
            code="segment_regression_guard",
            status="passed",
            message=(
                f"{len(qualifying)} scored PRD major-segment buckets across "
                f"{len(SEGMENT_DIMENSIONS)} dimensions have adequate sample sizes and no "
                "material active-vs-Elo log-loss regression; "
                f"weakest bucket is {worst_segment.dimension}:{worst_segment.segment} "
                f"at {worst_segment.log_loss_lift_pct:.2f}% lift."
            ),
            metric_name="segment_min_log_loss_lift_pct",
            metric_value=worst_segment.log_loss_lift_pct,
            threshold=REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT,
            decision_impact="Segment regression gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="segment_regression_guard",
        status="blocked",
        message=(
            "No qualifying segment buckets could be built from scored predictions and "
            f"{SEGMENT_BASELINE_COMPONENT} baseline components."
        ),
        metric_name="segment_min_log_loss_lift_pct",
        threshold=REQUIRED_SEGMENT_LOG_LOSS_LIFT_PCT,
        decision_impact="Block promotion until major-segment regressions are measured.",
    )


def promoted_artifact_gate(db: Session) -> ModelPromotionGate:
    promoted = promoted_model_artifacts(db)
    if promoted:
        return ModelPromotionGate(
            code="promoted_artifact_available",
            status="passed",
            message=f"{len(promoted)} promoted model artifact(s) are available.",
            decision_impact="Promoted artifact inventory is available for gate review.",
        )
    return ModelPromotionGate(
        code="promoted_artifact_available",
        status="blocked",
        message="No promoted advanced model artifact is stored for promotion review.",
        decision_impact="Block promotion until a candidate artifact is promoted with metadata.",
    )


def audit_pack_gate(db: Session) -> ModelPromotionGate:
    run = latest_publication_run(db)
    audit_pack = build_audit_pack(run, db)
    if (
        audit_pack.evidence_status == "present"
        and audit_pack.readiness_label != "blocked"
        and audit_pack.unresolved_critical_issue_count == 0
    ):
        return ModelPromotionGate(
            code="audit_pack_required",
            status="passed",
            message=(
                f"Prediction audit pack {audit_pack.audit_pack_id} exists with no "
                "unresolved critical issues."
            ),
            decision_impact="Audit-pack gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="audit_pack_required",
        status="blocked",
        message=(
            f"prediction_audit_pack evidence is {audit_pack.evidence_status}; "
            f"{audit_pack.unresolved_critical_issue_count} unresolved critical issue(s) "
            "block promotion."
        ),
        decision_impact="Block every model promotion until audit packs and critical-issue gates exist.",
    )


def publication_memo_gate(db: Session) -> ModelPromotionGate:
    run = latest_publication_run(db)
    memo = build_publication_memo(run, db)
    if memo.evidence_status == "present" and memo.recommendation in {
        "publish",
        "publish_with_caveats",
    }:
        return ModelPromotionGate(
            code="publication_memo_required",
            status="passed",
            message=(
                f"Publication memo {memo.memo_id} recommends {memo.recommendation}."
            ),
            decision_impact="Publication memo gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="publication_memo_required",
        status="blocked",
        message=(
            f"model_publication_memo evidence is {memo.evidence_status} and "
            f"recommends {memo.recommendation}; promotion decision log is incomplete."
        ),
        decision_impact="Block promotion until decision memos are generated and linked.",
    )


def source_lineage_gate(db: Session) -> ModelPromotionGate:
    artifacts = promoted_model_artifacts(db)
    lineage_ready = any(fresh_artifact_source_lineage_ready(artifact) for artifact in artifacts)
    if lineage_ready:
        return ModelPromotionGate(
            code="source_lineage_required",
            status="passed",
            message="At least one promoted artifact carries fresh source-lineage metadata.",
            decision_impact="Source-lineage evidence is available for promotion review.",
        )
    return ModelPromotionGate(
        code="source_lineage_required",
        status="blocked",
        message=(
            "Promoted artifact source lineage is missing, stale, or no promoted artifact "
            "exists; promotion cannot tie model output back to training/evaluation inputs."
        ),
        decision_impact="Block promotion until source lineage is stored with the artifact.",
    )


def model_thesis_gate(db: Session) -> ModelPromotionGate:
    tracker = build_model_thesis_tracker(db)
    if tracker.evidence_status == "present":
        return ModelPromotionGate(
            code="model_thesis_required",
            status="passed",
            message=(
                "Model thesis tracker covers all required components with kill criteria "
                "and action triggers."
            ),
            decision_impact="Model thesis gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="model_thesis_required",
        status="blocked",
        message=(
            f"model_thesis_tracker evidence is {tracker.evidence_status}; missing "
            f"components: {', '.join(tracker.summary.missing_components) or 'none'}; "
            f"kill criteria breaches: {tracker.summary.kill_criteria_breaches}."
        ),
        decision_impact="Block promotion until model thesis and kill criteria are explicit.",
    )


def risk_register_gate(db: Session) -> ModelPromotionGate:
    risk_register = build_risk_register(db)
    if risk_register.evidence_status == "present":
        return ModelPromotionGate(
            code="risk_register_required",
            status="passed",
            message=(
                f"Prediction risk register contains {risk_register.summary.item_count} "
                "risk item(s) with mitigation and monitoring triggers."
            ),
            decision_impact="Risk register gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="risk_register_required",
        status="blocked",
        message=(
            f"prediction_risk_register evidence is {risk_register.evidence_status}; "
            f"{risk_register.summary.blocking_count} blocking issue(s) remain."
        ),
        decision_impact="Block promotion until publication risks have explicit mitigations.",
    )


def catalyst_calendar_gate(db: Session) -> ModelPromotionGate:
    tournament_id = latest_publication_tournament_id(db)
    if tournament_id is None:
        return ModelPromotionGate(
            code="catalyst_calendar_required",
            status="blocked",
            message="No tournament context is available for catalyst-calendar review.",
            decision_impact="Block promotion until the candidate is tied to a tournament slate.",
        )
    catalysts = build_tournament_catalysts(tournament_id, db)
    if catalysts.evidence_status == "present":
        return ModelPromotionGate(
            code="catalyst_calendar_required",
            status="passed",
            message=(
                f"Tournament catalyst calendar has {catalysts.summary.catalyst_count} "
                "tracked catalyst(s) and no high-impact ownership gaps."
            ),
            decision_impact="Catalyst calendar gate passed for promotion review.",
        )
    return ModelPromotionGate(
        code="catalyst_calendar_required",
        status="blocked",
        message=(
            f"tournament_catalyst_calendar evidence is {catalysts.evidence_status}; "
            f"{catalysts.summary.blocking_count} blocking issue(s) remain."
        ),
        decision_impact=(
            "Block promotion until high-impact lineup, injury, kickoff, result, and "
            "calibration catalysts have owners and decision implications."
        ),
    )


def segment_observations(db: Session) -> list[SegmentObservation]:
    home_team = aliased(Team)
    away_team = aliased(Team)
    rows = db.execute(
        select(
            MatchPrediction.id.label("prediction_id"),
            MatchPrediction.p_home,
            MatchPrediction.p_draw,
            MatchPrediction.p_away,
            MatchPrediction.predicted_class,
            MatchPrediction.confidence,
            MatchPrediction.result_wdl,
            MatchPrediction.log_loss,
            MatchPrediction.brier_score,
            PredictionComponent.p_home.label("baseline_p_home"),
            PredictionComponent.p_draw.label("baseline_p_draw"),
            PredictionComponent.p_away.label("baseline_p_away"),
            Match.venue_type,
            Match.venue_country_code,
            home_team.country_code.label("home_country_code"),
            away_team.country_code.label("away_country_code"),
            Match.stage,
            Match.round,
            LineupFeatureSnapshot.home_status.label("lineup_home_status"),
            LineupFeatureSnapshot.away_status.label("lineup_away_status"),
            LineupFeatureSnapshot.lineup_certainty_home,
            LineupFeatureSnapshot.lineup_certainty_away,
            MatchFeatureSnapshot.features_jsonb.label("match_features_json"),
        )
        .select_from(MatchPrediction)
        .join(Match, Match.id == MatchPrediction.match_id)
        .join(home_team, home_team.id == Match.home_team_id)
        .join(away_team, away_team.id == Match.away_team_id)
        .join(
            PredictionComponent,
            PredictionComponent.match_prediction_id == MatchPrediction.id,
        )
        .outerjoin(
            LineupFeatureSnapshot,
            LineupFeatureSnapshot.match_prediction_id == MatchPrediction.id,
        )
        .outerjoin(
            MatchFeatureSnapshot,
            MatchFeatureSnapshot.match_prediction_id == MatchPrediction.id,
        )
        .where(
            MatchPrediction.prediction_type != "historical_backtest",
            MatchPrediction.result_wdl.is_not(None),
            MatchPrediction.log_loss.is_not(None),
            MatchPrediction.brier_score.is_not(None),
            PredictionComponent.component_name == SEGMENT_BASELINE_COMPONENT,
        )
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
        .limit(SEGMENT_MAX_OBSERVATIONS)
    ).all()
    return [
        SegmentObservation(
            prediction_id=row.prediction_id,
            p_home=row.p_home,
            p_draw=row.p_draw,
            p_away=row.p_away,
            predicted_class=row.predicted_class,
            confidence=row.confidence,
            result_wdl=row.result_wdl,
            log_loss=row.log_loss,
            brier_score=row.brier_score,
            baseline_p_home=row.baseline_p_home,
            baseline_p_draw=row.baseline_p_draw,
            baseline_p_away=row.baseline_p_away,
            venue_type=row.venue_type,
            venue_country_code=row.venue_country_code,
            home_country_code=row.home_country_code,
            away_country_code=row.away_country_code,
            stage=row.stage,
            round=row.round,
            lineup_home_status=row.lineup_home_status,
            lineup_away_status=row.lineup_away_status,
            lineup_certainty_home=row.lineup_certainty_home,
            lineup_certainty_away=row.lineup_certainty_away,
            match_features_json=(
                dict(row.match_features_json)
                if isinstance(row.match_features_json, Mapping)
                else None
            ),
        )
        for row in rows
    ]


def build_segment_metrics(observations: list[SegmentObservation]) -> list[SegmentMetric]:
    grouped: dict[tuple[str, str], list[SegmentObservation]] = {}
    for observation in observations:
        for dimension, segment in prediction_segments(observation).items():
            grouped.setdefault((dimension, segment), []).append(observation)

    rows: list[SegmentMetric] = []
    for (dimension, segment), items in sorted(grouped.items()):
        active_losses = [observation.log_loss for observation in items]
        active_briers = [observation.brier_score for observation in items]
        baseline_losses = [
            log_loss(
                ProbabilityTriplet(
                    observation.baseline_p_home,
                    observation.baseline_p_draw,
                    observation.baseline_p_away,
                ),
                observation.result_wdl,  # type: ignore[arg-type]
            )
            for observation in items
        ]
        baseline_briers = [
            multiclass_brier_score(
                ProbabilityTriplet(
                    observation.baseline_p_home,
                    observation.baseline_p_draw,
                    observation.baseline_p_away,
                ),
                observation.result_wdl,  # type: ignore[arg-type]
            )
            for observation in items
        ]
        if not active_losses or not baseline_losses:
            continue
        baseline_log_loss = average(baseline_losses)
        active_log_loss = average(active_losses)
        lift_pct = (
            round(((baseline_log_loss - active_log_loss) / baseline_log_loss) * 100.0, 6)
            if baseline_log_loss > 0
            else 0.0
        )
        rows.append(
            SegmentMetric(
                dimension=dimension,
                segment=segment,
                sample_count=len(items),
                active_log_loss=round(active_log_loss, 6),
                baseline_log_loss=round(baseline_log_loss, 6),
                log_loss_lift_pct=lift_pct,
                active_brier_score=round(average(active_briers), 6) if active_briers else 0.0,
                baseline_brier_score=(
                    round(average(baseline_briers), 6) if baseline_briers else 0.0
                ),
            )
        )
    return rows


def prediction_segments(observation: SegmentObservation) -> dict[str, str]:
    return {
        "confederation": confederation_segment(observation),
        "favorite_underdog": favorite_underdog_segment(observation),
        "venue_type": venue_type_segment(observation),
        "lineup_certainty": lineup_certainty_segment(observation),
        "group_match_number": group_match_number_segment(observation),
    }


def top_probability_bucket(observation: SegmentObservation) -> str:
    top_probability = max(observation.p_home, observation.p_draw, observation.p_away)
    if top_probability < 0.45:
        return "low"
    if top_probability < 0.60:
        return "medium"
    return "high"


def predicted_outcome_segment(value: str | None) -> str:
    return {"H": "home", "D": "draw", "A": "away"}.get(value or "", "unknown")


def confederation_segment(observation: SegmentObservation) -> str:
    home_confederation = country_confederation(observation.home_country_code)
    away_confederation = country_confederation(observation.away_country_code)
    if home_confederation == "unknown" or away_confederation == "unknown":
        return "unknown"
    if home_confederation == away_confederation:
        return f"same_{home_confederation.lower()}"
    return "cross_confederation"


def favorite_underdog_segment(observation: SegmentObservation) -> str:
    margin = observation.baseline_p_home - observation.baseline_p_away
    if abs(margin) < 0.05:
        return "balanced"
    favorite = "home" if margin > 0 else "away"
    if abs(margin) >= 0.15:
        return f"strong_{favorite}_favorite"
    return f"{favorite}_favorite"


def venue_type_segment(observation: SegmentObservation) -> str:
    venue_country = normalized_country_code(observation.venue_country_code)
    home_country = normalized_country_code(observation.home_country_code)
    away_country = normalized_country_code(observation.away_country_code)
    if venue_country and venue_country == home_country:
        return "host_home"
    if venue_country and venue_country == away_country:
        return "host_away"
    return safe_segment(observation.venue_type)


def lineup_status_segment(observation: SegmentObservation) -> str:
    if observation.lineup_home_status is None or observation.lineup_away_status is None:
        return "missing"
    statuses = {
        safe_segment(observation.lineup_home_status),
        safe_segment(observation.lineup_away_status),
    }
    if len(statuses) == 1:
        return statuses.pop()
    if "official" in statuses:
        return "mixed_official"
    if "expected" in statuses:
        return "mixed_expected"
    return "mixed"


def lineup_certainty_segment(observation: SegmentObservation) -> str:
    values = [
        value
        for value in (
            observation.lineup_certainty_home,
            observation.lineup_certainty_away,
        )
        if value is not None
    ]
    if not values:
        return "missing"
    floor = min(values)
    if floor >= 0.85:
        return "high"
    if floor >= 0.60:
        return "medium"
    if floor > 0:
        return "low"
    return "missing"


def group_match_number_segment(observation: SegmentObservation) -> str:
    feature_number = group_match_number_from_features(observation.match_features_json)
    if feature_number is not None:
        return f"group_match_{feature_number}"
    label = f"{observation.stage or ''} {observation.round or ''}".lower()
    matchday = re.search(r"matchday\s*(\d+)", label)
    if matchday:
        return f"group_match_{matchday.group(1)}"
    if any(marker in label for marker in ("round of", "knockout", "quarter", "semi", "final")):
        return "knockout"
    if "group" in label:
        return "group_unknown"
    return "unknown"


def group_match_number_from_features(features: Mapping[str, object] | None) -> int | None:
    if features is None:
        return None
    numbers: list[int] = []
    for key in ("home_group_match_number", "away_group_match_number"):
        value = features.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if value > 0:
            numbers.append(int(round(value)))
    return max(numbers) if numbers else None


def tournament_phase_segment(observation: SegmentObservation) -> str:
    label = f"{observation.stage or ''} {observation.round or ''}".lower()
    if any(
        marker in label
        for marker in (
            "round of",
            "knockout",
            "quarter",
            "semi",
            "final",
            "third place",
        )
    ):
        return "knockout"
    if "group" in label or "matchday" in label:
        return "group"
    return "unknown"


def safe_segment(value: object) -> str:
    text = str(value or "").strip().lower().replace(" ", "_")
    return text or "unknown"


def normalized_country_code(country_code: str | None) -> str | None:
    if country_code is None:
        return None
    text = country_code.strip().upper()
    return text or None


def country_confederation(country_code: str | None) -> str:
    normalized = normalized_country_code(country_code)
    if normalized is None:
        return "unknown"
    return FIFA_COUNTRY_CONFEDERATIONS.get(normalized, "unknown")


def average(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def promoted_model_artifacts(db: Session) -> list[ModelArtifact]:
    return db.scalars(
        select(ModelArtifact)
        .where(
            ModelArtifact.status == "promoted",
            ModelArtifact.model_key.in_(
                ["blender_v2", "lightgbm_multiclass", "feature_blender_v1"]
            ),
        )
        .order_by(ModelArtifact.promoted_at.desc().nullslast(), ModelArtifact.created_at.desc())
    ).all()


def latest_publication_tournament_id(db: Session) -> str | None:
    row = db.execute(
        select(Match.competition_id)
        .join(MatchPrediction, MatchPrediction.match_id == Match.id)
        .where(
            MatchPrediction.prediction_type != "historical_backtest",
            MatchPrediction.status == "current",
        )
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.desc())
    ).first()
    return str(row[0]) if row else None


def best_model_key_for_log_loss(comparison: list[MetricComparisonRow]) -> str | None:
    candidates = [
        row
        for row in comparison
        if row.metrics.get("log_loss") is not None
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda row: row.metrics["log_loss"]).model_key
