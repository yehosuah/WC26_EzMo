from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    CalibrationRun,
    Competition,
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    ModelMetric,
    PredictionRun,
)
from app.predictions.service import ELO_WEIGHT, POISSON_WEIGHT
from app.schemas import (
    CalibrationBucketView,
    ConfidenceBucketView,
    CompetitionRef,
    MetricComparisonRow,
    ModelCalibrationResponse,
    ModelCalibrationMismatch,
    ModelCommandCenterResponse,
    ModelDisagreementRow,
    ModelDisagreementsResponse,
    ModelDriftMetric,
    ModelDriftResponse,
    ModelFeatureImportanceResponse,
    ModelFeatureImportanceRow,
    ModelPerformanceResponse,
    ModelPerformanceSummary,
    ModelPredictionCoverage,
    ModelRunDetailResponse,
    ModelRunPredictionRow,
    ModelRunRow,
    ModelRunsResponse,
    ModelStaleInputRow,
    ModelWarning,
    PredictionCall,
    ProbabilityTripletView,
    RollingMetricRow,
)
from wc26.evaluation.metrics import (
    CalibrationRecord,
    ProbabilityTriplet,
    classwise_calibration_buckets,
    confidence_bucket_summary,
    draw_calibration_error,
)

router = APIRouter(tags=["model"])

MODEL_LABELS = {
    "active_model": "Active model",
    "elo_only": "Elo-only baseline",
    "poisson_only": "Poisson-only baseline",
}

PROBABILITY_CLASS_LABELS = {
    "H": "home",
    "D": "draw",
    "A": "away",
}


@router.get("/model/summary", response_model=ModelCommandCenterResponse)
def get_model_summary(db: Session = Depends(get_db)) -> ModelCommandCenterResponse:
    generated_at = datetime.now(timezone.utc)
    competition = world_cup_2026_competition(db)
    latest_run = latest_prediction_run(db)
    if competition is None:
        return ModelCommandCenterResponse(
            generated_at=generated_at,
            tournament=None,
            latest_run=model_run_row(latest_run) if latest_run is not None else None,
            prediction_coverage=ModelPredictionCoverage(
                total_scheduled=0,
                predicted_scheduled=0,
                missing_scheduled=0,
                coverage_rate=0.0,
            ),
            calibration_mismatch=calibration_mismatch(latest_run, db),
            disagreements=[],
            stale_inputs=[],
            warnings=[
                ModelWarning(
                    severity="critical",
                    code="world_cup_2026_tournament_missing",
                    message="No World Cup 2026 tournament fixtures are available for prediction operations.",
                )
            ],
        )

    scheduled_matches = current_world_cup_slate(db, competition_id=competition.id)
    latest_predictions = latest_predictions_by_match(db, scheduled_matches)
    stale_inputs = stale_input_rows(
        db,
        scheduled_matches=scheduled_matches,
        latest_predictions=latest_predictions,
        latest_run=latest_run,
    )
    mismatch = calibration_mismatch(latest_run, db)
    coverage = prediction_coverage(scheduled_matches, latest_predictions)
    warnings = summary_warnings(coverage, mismatch, stale_inputs)
    return ModelCommandCenterResponse(
        generated_at=generated_at,
        tournament=competition_ref(competition),
        latest_run=model_run_row(latest_run) if latest_run is not None else None,
        prediction_coverage=coverage,
        calibration_mismatch=mismatch,
        disagreements=current_slate_disagreements(list(latest_predictions.values()), limit=8),
        stale_inputs=stale_inputs[:12],
        warnings=warnings,
    )


@router.get("/model/runs", response_model=ModelRunsResponse)
def get_model_runs(db: Session = Depends(get_db)) -> ModelRunsResponse:
    runs = db.scalars(
        select(PredictionRun).order_by(PredictionRun.started_at.desc(), PredictionRun.id.asc())
    ).all()
    return ModelRunsResponse(
        generated_at=datetime.now(timezone.utc),
        runs=[model_run_row(run) for run in runs],
    )


@router.get("/model/runs/{run_id}", response_model=ModelRunDetailResponse)
def get_model_run(run_id: str, db: Session = Depends(get_db)) -> ModelRunDetailResponse:
    run = db.get(PredictionRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Model run not found")
    predictions = db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.prediction_run_id == run.id)
        .order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).all()
    return ModelRunDetailResponse(
        generated_at=datetime.now(timezone.utc),
        run=model_run_row(run),
        predictions=[model_run_prediction_row(prediction) for prediction in predictions],
    )


@router.get("/model/performance", response_model=ModelPerformanceResponse)
def get_model_performance(db: Session = Depends(get_db)) -> ModelPerformanceResponse:
    generated_at = datetime.now(timezone.utc)
    comparison = metric_comparison(db)
    best_model_key = _best_model_key(comparison)
    warnings = model_warnings(db)
    return ModelPerformanceResponse(
        generated_at=generated_at,
        summary=ModelPerformanceSummary(
            scored_predictions=len(scored_predictions(db)),
            best_model_key=best_model_key,
            warnings_count=len(warnings),
        ),
        model_comparison=comparison,
        rolling_metrics=rolling_metrics(db),
        best_calls=prediction_calls(db, best=True),
        worst_calls=prediction_calls(db, best=False),
        warnings=warnings,
    )


@router.get("/model/drift", response_model=ModelDriftResponse)
def get_model_drift(db: Session = Depends(get_db)) -> ModelDriftResponse:
    metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.metric_name.asc(),
            ModelMetric.window_end.desc(),
            ModelMetric.computed_at.desc(),
        )
    ).all()
    rows: list[ModelDriftMetric] = []
    for metric_name in sorted({metric.metric_name for metric in metrics}):
        metric_rows = [metric for metric in metrics if metric.metric_name == metric_name]
        latest = metric_rows[0] if metric_rows else None
        previous = metric_rows[1] if len(metric_rows) > 1 else None
        rows.append(
            ModelDriftMetric(
                metric_name=metric_name,
                latest_value=latest.metric_value if latest is not None else None,
                previous_value=previous.metric_value if previous is not None else None,
                delta=(
                    latest.metric_value - previous.metric_value
                    if latest is not None and previous is not None
                    else None
                ),
                sample_count=latest.sample_count if latest is not None else 0,
            )
        )
    warnings = model_warnings(db)
    if not rows:
        warnings.append(
            ModelWarning(
                severity="info",
                code="drift_metrics_unavailable",
                message="No model metric windows are stored yet for drift comparison.",
            )
        )
    return ModelDriftResponse(
        generated_at=datetime.now(timezone.utc),
        metrics=rows,
        warnings=warnings,
    )


@router.get("/model/feature-importance", response_model=ModelFeatureImportanceResponse)
def get_model_feature_importance() -> ModelFeatureImportanceResponse:
    return ModelFeatureImportanceResponse(
        generated_at=datetime.now(timezone.utc),
        features=[
            ModelFeatureImportanceRow(
                feature_name="elo",
                feature_group="team_strength",
                weight=ELO_WEIGHT,
                included_in_active_model=True,
                source="fixed_blend",
            ),
            ModelFeatureImportanceRow(
                feature_name="poisson_score_model",
                feature_group="goal_generation",
                weight=POISSON_WEIGHT,
                included_in_active_model=True,
                source="fixed_blend",
            ),
            ModelFeatureImportanceRow(
                feature_name="lineup",
                feature_group="player_layer",
                weight=0.0,
                included_in_active_model=False,
                source="snapshot_explanation",
            ),
            ModelFeatureImportanceRow(
                feature_name="chemistry",
                feature_group="player_relationships",
                weight=0.0,
                included_in_active_model=False,
                source="snapshot_explanation",
            ),
            ModelFeatureImportanceRow(
                feature_name="matchup",
                feature_group="opponent_interaction",
                weight=0.0,
                included_in_active_model=False,
                source="snapshot_explanation",
            ),
        ],
        warnings=[
            ModelWarning(
                severity="info",
                code="fixed_blend_no_trained_importance",
                message="Feature weights describe the current fixed blend; trained model importance is not available yet.",
            )
        ],
    )


@router.get("/model/disagreements", response_model=ModelDisagreementsResponse)
def get_model_disagreements(db: Session = Depends(get_db)) -> ModelDisagreementsResponse:
    predictions = db.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
    ).all()
    items: list[ModelDisagreementRow] = []
    for prediction in predictions:
        for component in prediction.components:
            if component.component_name not in {"elo", "poisson_score_model"}:
                continue
            gap = 0.5 * (
                abs(prediction.p_home - component.p_home)
                + abs(prediction.p_draw - component.p_draw)
                + abs(prediction.p_away - component.p_away)
            )
            items.append(model_disagreement_row(prediction, component, gap))
    items.sort(key=lambda row: (-row.gap, row.kickoff_at, row.match_id, row.baseline))
    warnings: list[ModelWarning] = []
    if not items:
        warnings.append(
            ModelWarning(
                severity="info",
                code="disagreements_unavailable",
                message="No baseline components are stored yet for disagreement analysis.",
            )
        )
    return ModelDisagreementsResponse(
        generated_at=datetime.now(timezone.utc),
        items=items[:25],
        warnings=warnings,
    )


@router.get("/model/calibration", response_model=ModelCalibrationResponse)
def get_model_calibration(db: Session = Depends(get_db)) -> ModelCalibrationResponse:
    generated_at = datetime.now(timezone.utc)
    records = calibration_records(scored_predictions(db))
    buckets = classwise_calibration_buckets(records, bucket_count=10)
    confidence_buckets = confidence_bucket_summary(records)
    warnings = model_warnings(db)
    return ModelCalibrationResponse(
        generated_at=generated_at,
        sample_count=len(records),
        draw_calibration_error=draw_calibration_error(records, bucket_count=10),
        classwise_buckets=[
            CalibrationBucketView(
                outcome_class=bucket.outcome_class,
                bucket_index=bucket.bucket_index,
                label=bucket.label,
                lower_bound=bucket.lower_bound,
                upper_bound=bucket.upper_bound,
                count=bucket.count,
                avg_predicted=bucket.avg_predicted,
                observed_rate=bucket.observed_rate,
                calibration_error=bucket.calibration_error,
            )
            for bucket in buckets
        ],
        confidence_buckets=[
            ConfidenceBucketView(
                label=bucket.label,
                lower_bound=bucket.lower_bound,
                upper_bound=bucket.upper_bound,
                count=bucket.count,
                accuracy=bucket.accuracy,
                avg_confidence=bucket.avg_confidence,
                avg_log_loss=bucket.avg_log_loss,
                avg_brier_score=bucket.avg_brier_score,
            )
            for bucket in confidence_buckets
        ],
        warnings=warnings,
    )


def model_run_row(run: PredictionRun) -> ModelRunRow:
    return ModelRunRow(
        run_id=run.id,
        model_version=run.model_version,
        feature_version=run.feature_version,
        calibration_version=run.calibration_version,
        started_at=run.started_at,
        completed_at=run.completed_at,
        status=run.status,
        predictions_count=len(run.predictions),
        metadata=run.metadata_json,
    )


def model_run_prediction_row(prediction: MatchPrediction) -> ModelRunPredictionRow:
    match: Match = prediction.match
    return ModelRunPredictionRow(
        prediction_id=prediction.id,
        match_id=prediction.match_id,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        confidence=prediction.confidence,
        status=prediction.status,
    )


def scored_predictions(db: Session) -> list[MatchPrediction]:
    return db.scalars(
        select(MatchPrediction)
        .where(
            MatchPrediction.result_wdl.is_not(None),
            MatchPrediction.log_loss.is_not(None),
            MatchPrediction.brier_score.is_not(None),
            MatchPrediction.ranked_probability_score.is_not(None),
        )
        .order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id.asc())
    ).all()


def metric_comparison(db: Session) -> list[MetricComparisonRow]:
    metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.model_key.asc(),
            ModelMetric.metric_name.asc(),
            ModelMetric.computed_at.desc(),
        )
    ).all()
    rows: list[MetricComparisonRow] = []
    for model_key in ("active_model", "elo_only", "poisson_only"):
        model_metrics = [metric for metric in metrics if metric.model_key == model_key]
        if not model_metrics:
            continue
        rows.append(
            MetricComparisonRow(
                model_key=model_key,
                label=MODEL_LABELS[model_key],
                model_version=model_metrics[-1].model_version,
                calibration_version=model_metrics[-1].calibration_version,
                sample_count=max(metric.sample_count for metric in model_metrics),
                metrics={
                    metric.metric_name: metric.metric_value
                    for metric in model_metrics
                },
            )
        )
    return rows


def rolling_metrics(db: Session) -> list[RollingMetricRow]:
    metrics = db.scalars(
        select(ModelMetric).order_by(
            ModelMetric.window_end.asc(),
            ModelMetric.model_key.asc(),
            ModelMetric.metric_name.asc(),
        )
    ).all()
    return [
        RollingMetricRow(
            model_key=metric.model_key,
            metric_name=metric.metric_name,
            metric_value=metric.metric_value,
            sample_count=metric.sample_count,
            window_start=metric.window_start,
            window_end=metric.window_end,
        )
        for metric in metrics
    ]


def prediction_calls(db: Session, *, best: bool, limit: int = 5) -> list[PredictionCall]:
    predictions = scored_predictions(db)
    predictions.sort(
        key=lambda prediction: prediction.log_loss if prediction.log_loss is not None else 999.0,
        reverse=not best,
    )
    return [_prediction_call(prediction) for prediction in predictions[:limit]]


def calibration_records(
    predictions: Iterable[MatchPrediction],
) -> list[CalibrationRecord]:
    return [
        CalibrationRecord(
            ProbabilityTriplet(prediction.p_home, prediction.p_draw, prediction.p_away),
            prediction.result_wdl,  # type: ignore[arg-type]
        )
        for prediction in predictions
        if prediction.result_wdl is not None
    ]


def model_warnings(db: Session) -> list[ModelWarning]:
    predictions = scored_predictions(db)
    warnings: list[ModelWarning] = []
    if len(predictions) < 20:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="small_sample",
                message="Calibration sample is small; treat bucket diagnostics as directional.",
                metric_name="scored_predictions",
                metric_value=float(len(predictions)),
            )
        )
    records = calibration_records(predictions)
    draw_error = draw_calibration_error(records, bucket_count=10) if records else 0.0
    if draw_error > 0.05:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="draw_calibration_error",
                message="Draw calibration is outside the target tolerance.",
                metric_name="draw_calibration_error",
                metric_value=draw_error,
            )
        )
    if not any(prediction.result_wdl == "D" for prediction in predictions):
        warnings.append(
            ModelWarning(
                severity="info",
                code="no_draw_results",
                message="No scored draw results are available yet, so draw calibration is underpowered.",
            )
        )
    return warnings


def _prediction_call(prediction: MatchPrediction) -> PredictionCall:
    match = prediction.match
    return PredictionCall(
        prediction_id=prediction.id,
        match_id=prediction.match_id,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        predicted_class=prediction.predicted_class,  # type: ignore[arg-type]
        result_wdl=prediction.result_wdl,  # type: ignore[arg-type]
        confidence=prediction.confidence,
        top_probability=max(prediction.p_home, prediction.p_draw, prediction.p_away),
        log_loss=prediction.log_loss or 0.0,
        brier_score=prediction.brier_score or 0.0,
        ranked_probability_score=prediction.ranked_probability_score or 0.0,
    )


def _best_model_key(comparison: list[MetricComparisonRow]) -> str | None:
    if not comparison:
        return None
    return min(
        comparison,
        key=lambda row: row.metrics.get("log_loss", float("inf")),
    ).model_key


def competition_ref(competition: Competition) -> CompetitionRef:
    return CompetitionRef(
        id=competition.id,
        slug=competition.slug,
        name=competition.name,
    )


def world_cup_2026_competition(db: Session) -> Competition | None:
    competitions = db.scalars(select(Competition).order_by(Competition.name.asc())).all()
    candidates = [
        competition
        for competition in competitions
        if any(season.season_key == "2026" or season.name == "2026" for season in competition.seasons)
    ]
    if not candidates:
        candidates = competitions

    def score(competition: Competition) -> tuple[int, str]:
        label = f"{competition.slug} {competition.name}".lower()
        value = 0
        if "fifa" in label:
            value += 6
        if "world" in label and "cup" in label:
            value += 6
        if "wc26" in label or "2026" in label:
            value += 5
        if competition.team_type == "national":
            value += 2
        return (-value, competition.name)

    ranked = sorted(candidates, key=score)
    if not ranked:
        return None
    best = ranked[0]
    best_label = f"{best.slug} {best.name}".lower()
    if any(token in best_label for token in ("world cup", "fifa", "wc26", "2026")):
        return best
    return None


def latest_prediction_run(db: Session) -> PredictionRun | None:
    return db.scalars(
        select(PredictionRun).order_by(PredictionRun.started_at.desc(), PredictionRun.id.desc())
    ).first()


def current_world_cup_slate(db: Session, *, competition_id: str) -> list[Match]:
    return db.scalars(
        select(Match)
        .where(Match.competition_id == competition_id, Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()


def latest_predictions_by_match(
    db: Session,
    matches: list[Match],
) -> dict[str, MatchPrediction]:
    match_ids = [match.id for match in matches]
    if not match_ids:
        return {}
    predictions = db.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id.in_(match_ids))
        .order_by(
            MatchPrediction.match_id.asc(),
            MatchPrediction.predicted_at.desc(),
            MatchPrediction.id.desc(),
        )
    ).all()
    latest: dict[str, MatchPrediction] = {}
    for prediction in predictions:
        latest.setdefault(prediction.match_id, prediction)
    return latest


def prediction_coverage(
    scheduled_matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
) -> ModelPredictionCoverage:
    total = len(scheduled_matches)
    predicted = sum(1 for match in scheduled_matches if match.id in latest_predictions)
    missing = total - predicted
    return ModelPredictionCoverage(
        total_scheduled=total,
        predicted_scheduled=predicted,
        missing_scheduled=missing,
        coverage_rate=round(predicted / total, 6) if total else 0.0,
    )


def calibration_mismatch(
    latest_run: PredictionRun | None,
    db: Session,
) -> ModelCalibrationMismatch:
    latest_trained = db.scalars(
        select(CalibrationRun)
        .where(
            CalibrationRun.status == "completed",
            CalibrationRun.completed_at.is_not(None),
            CalibrationRun.warning.is_(None),
            CalibrationRun.calibration_version != "uncalibrated_v0",
        )
        .order_by(CalibrationRun.completed_at.desc(), CalibrationRun.id.desc())
    ).first()
    run_calibration = latest_run.calibration_version if latest_run is not None else None
    trained_calibration = (
        latest_trained.calibration_version if latest_trained is not None else None
    )
    is_mismatch = (
        run_calibration is not None
        and trained_calibration is not None
        and run_calibration != trained_calibration
    )
    if is_mismatch:
        return ModelCalibrationMismatch(
            is_mismatch=True,
            latest_run_calibration=run_calibration,
            latest_trained_calibration=trained_calibration,
            severity="warning",
            message="Current tournament slate is uncalibrated while a trained calibration is available.",
        )
    if latest_run is None:
        message = "No prediction run is available for the current World Cup 2026 slate."
    elif trained_calibration is None:
        message = "No trained calibration is available; current predictions use the run calibration."
    else:
        message = "Current tournament predictions use the latest trained calibration."
    return ModelCalibrationMismatch(
        is_mismatch=False,
        latest_run_calibration=run_calibration,
        latest_trained_calibration=trained_calibration,
        severity="info",
        message=message,
    )


def current_slate_disagreements(
    predictions: list[MatchPrediction],
    *,
    limit: int,
) -> list[ModelDisagreementRow]:
    items: list[ModelDisagreementRow] = []
    for prediction in predictions:
        for component in prediction.components:
            if component.component_name not in {"elo", "poisson_score_model"}:
                continue
            gap = 0.5 * (
                abs(prediction.p_home - component.p_home)
                + abs(prediction.p_draw - component.p_draw)
                + abs(prediction.p_away - component.p_away)
            )
            items.append(model_disagreement_row(prediction, component, gap))
    items.sort(key=lambda row: (-row.gap, row.kickoff_at, row.match_id, row.baseline))
    return items[:limit]


def model_disagreement_row(
    prediction: MatchPrediction,
    component,
    gap: float,
) -> ModelDisagreementRow:
    model_probabilities = {
        "H": prediction.p_home,
        "D": prediction.p_draw,
        "A": prediction.p_away,
    }
    baseline_probabilities = {
        "H": component.p_home,
        "D": component.p_draw,
        "A": component.p_away,
    }
    largest_delta_class = max(
        model_probabilities,
        key=lambda outcome: abs(model_probabilities[outcome] - baseline_probabilities[outcome]),
    )
    model_top_class = max(model_probabilities, key=model_probabilities.get)
    baseline_top_class = max(baseline_probabilities, key=baseline_probabilities.get)
    baseline_label = component.component_name.replace("_", " ")
    direction = (
        "and changes the top class"
        if model_top_class != baseline_top_class
        else f"mostly on {PROBABILITY_CLASS_LABELS[largest_delta_class]} probability"
    )
    return ModelDisagreementRow(
        match_id=prediction.match_id,
        home_team=prediction.match.home_team.canonical_name,
        away_team=prediction.match.away_team.canonical_name,
        kickoff_at=prediction.match.kickoff_at,
        disagreement_type="model_vs_baseline",
        baseline=component.component_name,
        gap=round(gap, 6),
        largest_delta_class=largest_delta_class,  # type: ignore[arg-type]
        model_top_class=model_top_class,  # type: ignore[arg-type]
        baseline_top_class=baseline_top_class,  # type: ignore[arg-type]
        review_label="Review candidate",
        review_reason=(
            f"Final model differs from {baseline_label} by {gap:.1%} {direction}; "
            "inspect calibration and component drivers before treating confidence as stable."
        ),
        model_probabilities=ProbabilityTripletView(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        ),
        baseline_probabilities=ProbabilityTripletView(
            p_home=component.p_home,
            p_draw=component.p_draw,
            p_away=component.p_away,
        ),
    )


def stale_input_rows(
    db: Session,
    *,
    scheduled_matches: list[Match],
    latest_predictions: dict[str, MatchPrediction],
    latest_run: PredictionRun | None,
) -> list[ModelStaleInputRow]:
    prediction_ids = [prediction.id for prediction in latest_predictions.values()]
    lineup_prediction_ids = set(
        db.scalars(
            select(LineupFeatureSnapshot.match_prediction_id).where(
                LineupFeatureSnapshot.match_prediction_id.in_(prediction_ids)
            )
        ).all()
    ) if prediction_ids else set()
    feature_prediction_ids = set(
        db.scalars(
            select(MatchFeatureSnapshot.match_prediction_id).where(
                MatchFeatureSnapshot.match_prediction_id.in_(prediction_ids)
            )
        ).all()
    ) if prediction_ids else set()
    rows: list[ModelStaleInputRow] = []
    for match in scheduled_matches:
        prediction = latest_predictions.get(match.id)
        if prediction is None:
            rows.append(
                stale_input_row(
                    match,
                    code="prediction_missing",
                    severity="critical",
                    input_name="Prediction snapshot",
                    message="Scheduled World Cup fixture has no current prediction.",
                )
            )
            continue
        if latest_run is not None and prediction.prediction_run_id != latest_run.id:
            rows.append(
                stale_input_row(
                    match,
                    code="prediction_run_stale",
                    severity="warning",
                    input_name="Prediction run",
                    message="Fixture prediction was not produced by the latest tournament run.",
                )
            )
        if prediction.id not in lineup_prediction_ids:
            rows.append(
                stale_input_row(
                    match,
                    code="lineup_snapshot_missing",
                    severity="warning",
                    input_name="Lineup snapshot",
                    message="Current prediction is missing lineup inputs.",
                )
            )
        if prediction.id not in feature_prediction_ids:
            rows.append(
                stale_input_row(
                    match,
                    code="feature_snapshot_missing",
                    severity="warning",
                    input_name="Chemistry and matchup features",
                    message="Current prediction is missing chemistry or matchup feature inputs.",
                )
            )
    return sorted(rows, key=lambda row: (row.kickoff_at, row.severity, row.code, row.match_id))


def stale_input_row(
    match: Match,
    *,
    code: str,
    severity: str,
    input_name: str,
    message: str,
) -> ModelStaleInputRow:
    return ModelStaleInputRow(
        match_id=match.id,
        home_team=match.home_team.canonical_name,
        away_team=match.away_team.canonical_name,
        kickoff_at=match.kickoff_at,
        code=code,
        severity=severity,  # type: ignore[arg-type]
        input_name=input_name,
        message=message,
    )


def summary_warnings(
    coverage: ModelPredictionCoverage,
    mismatch: ModelCalibrationMismatch,
    stale_inputs: list[ModelStaleInputRow],
) -> list[ModelWarning]:
    warnings: list[ModelWarning] = []
    if coverage.missing_scheduled:
        warnings.append(
            ModelWarning(
                severity="critical",
                code="prediction_coverage_incomplete",
                message=(
                    f"{coverage.missing_scheduled} scheduled World Cup fixtures are missing "
                    "current predictions."
                ),
                metric_name="prediction_coverage",
                metric_value=coverage.coverage_rate,
            )
        )
    if mismatch.is_mismatch:
        warnings.append(
            ModelWarning(
                severity=mismatch.severity,
                code="calibration_mismatch",
                message=mismatch.message,
            )
        )
    if stale_inputs:
        warnings.append(
            ModelWarning(
                severity="warning",
                code="stale_tournament_inputs",
                message=f"{len(stale_inputs)} current-slate input issues need operator review.",
                metric_name="stale_inputs",
                metric_value=float(len(stale_inputs)),
            )
        )
    return warnings
