from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.publication_evidence import populate_publication_evidence
from app.domain.ids import stable_entity_id
from app.models import Match, MatchPrediction, ModelMetric, PredictionComponent, PredictionRun
from app.predictions.service import (
    DEFAULT_SNAPSHOT_FLUSH_BATCH_SIZE,
    run_prediction_snapshots as _run_prediction_snapshots,
)
from app.schemas import PublicationEvidenceGenerationResponse
from wc26.evaluation.metrics import (
    ProbabilityTriplet,
    log_loss,
    multiclass_brier_score,
    ranked_probability_score,
)


@dataclass(frozen=True)
class ScoreSummary:
    scored_predictions: int
    metric_rows: int


@dataclass(frozen=True)
class MetricObservation:
    model_key: str
    model_version: str
    calibration_version: str
    predicted_at: datetime
    log_loss: float
    brier_score: float
    ranked_probability_score: float


def run_live_prediction_snapshots(
    db: Session,
    *,
    predicted_at: datetime | None = None,
    flush_batch_size: int | None = DEFAULT_SNAPSHOT_FLUSH_BATCH_SIZE,
) -> PredictionRun:
    return run_prediction_snapshots(
        db,
        predicted_at=predicted_at,
        run_kind="live",
        flush_batch_size=flush_batch_size,
    )


def run_prediction_snapshots(
    db: Session,
    *,
    predicted_at: datetime | None = None,
    run_kind: str = "live",
    flush_batch_size: int | None = DEFAULT_SNAPSHOT_FLUSH_BATCH_SIZE,
) -> PredictionRun:
    run = _run_prediction_snapshots(
        db,
        predicted_at=predicted_at,
        run_kind=run_kind,
        flush_batch_size=flush_batch_size,
    )
    ensure_publication_evidence_for_run(db, run=run)
    return run


def ensure_publication_evidence_for_run(
    db: Session,
    *,
    run: PredictionRun,
    generated_at: datetime | None = None,
) -> PublicationEvidenceGenerationResponse | None:
    if run.run_kind != "live" or run.status != "completed":
        return None
    response = populate_publication_evidence(db, run=run, generated_at=generated_at)
    db.commit()
    db.refresh(run)
    return response


def score_completed_predictions(
    db: Session,
    *,
    computed_at: datetime | None = None,
) -> ScoreSummary:
    computed_at = _ensure_utc(computed_at or datetime.now(timezone.utc))
    predictions = db.scalars(
        select(MatchPrediction)
        .join(Match, MatchPrediction.match_id == Match.id)
        .where(
            Match.status == "final",
            Match.target_wdl.is_not(None),
            MatchPrediction.result_wdl.is_(None),
        )
        .order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).all()

    observations: list[MetricObservation] = []
    for prediction in predictions:
        match = prediction.match
        if match.target_wdl is None:
            continue
        probabilities = ProbabilityTriplet(
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
        )
        prediction.result_wdl = match.target_wdl
        prediction.log_loss = log_loss(probabilities, match.target_wdl)
        prediction.brier_score = multiclass_brier_score(probabilities, match.target_wdl)
        prediction.ranked_probability_score = ranked_probability_score(
            probabilities,
            match.target_wdl,
        )
        prediction.status = "scored"
        observations.append(
            MetricObservation(
                model_key="active_model",
                model_version=prediction.model_version,
                calibration_version=prediction.calibration_version,
                predicted_at=prediction.predicted_at,
                log_loss=prediction.log_loss,
                brier_score=prediction.brier_score,
                ranked_probability_score=prediction.ranked_probability_score,
            )
        )
        observations.extend(_baseline_observations(prediction, match.target_wdl))

    metric_rows = _persist_metric_aggregates(db, observations, computed_at=computed_at)
    db.commit()
    return ScoreSummary(scored_predictions=len(predictions), metric_rows=metric_rows)


def _baseline_observations(
    prediction: MatchPrediction,
    target_wdl: str,
) -> list[MetricObservation]:
    rows: list[MetricObservation] = []
    for model_key, component_name in (
        ("elo_only", "elo"),
        ("poisson_only", "poisson_score_model"),
    ):
        component = next(
            (
                candidate
                for candidate in prediction.components
                if candidate.component_name == component_name
            ),
            None,
        )
        if component is None:
            continue
        probabilities = ProbabilityTriplet(component.p_home, component.p_draw, component.p_away)
        rows.append(
            MetricObservation(
                model_key=model_key,
                model_version=component_name,
                calibration_version="component_baseline",
                predicted_at=prediction.predicted_at,
                log_loss=log_loss(probabilities, target_wdl),
                brier_score=multiclass_brier_score(probabilities, target_wdl),
                ranked_probability_score=ranked_probability_score(probabilities, target_wdl),
            )
        )
    return rows


def _persist_metric_aggregates(
    db: Session,
    observations: Iterable[MetricObservation],
    *,
    computed_at: datetime,
) -> int:
    materialized = list(observations)
    metric_rows = 0
    for model_key in sorted({observation.model_key for observation in materialized}):
        model_observations = [
            observation for observation in materialized if observation.model_key == model_key
        ]
        if not model_observations:
            continue
        predicted_times = [_ensure_utc(observation.predicted_at) for observation in model_observations]
        window_start = min(predicted_times)
        window_end = max(predicted_times)
        for metric_name in ("log_loss", "brier_score", "ranked_probability_score"):
            metric_value = sum(
                getattr(observation, metric_name) for observation in model_observations
            ) / len(model_observations)
            metric_id = stable_entity_id(
                "metric",
                model_key,
                metric_name,
                window_start.isoformat(),
                window_end.isoformat(),
                readable=model_key,
            )
            metric = db.get(ModelMetric, metric_id)
            if metric is None:
                metric = ModelMetric(id=metric_id)
                db.add(metric)
            metric.model_key = model_key
            metric.model_version = model_observations[-1].model_version
            metric.calibration_version = model_observations[-1].calibration_version
            metric.metric_name = metric_name
            metric.metric_value = metric_value
            metric.sample_count = len(model_observations)
            metric.window_start = window_start
            metric.window_end = window_end
            metric.computed_at = computed_at
            metric.dimensions_json = {"source": "score_completed_predictions"}
            metric_rows += 1
    return metric_rows


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
