from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.models import Match, MatchPrediction, PredictionRun
from app.predictions.elo import EloModel
from app.predictions.probabilities import (
    confidence_for,
    entropy_for,
    predicted_class_for,
)
from wc26.evaluation.metrics import (
    ProbabilityTriplet,
    log_loss,
    multiclass_brier_score,
    ranked_probability_score,
)

BACKTEST_MODEL_VERSION = "historical_backtest_v0"
BACKTEST_FEATURE_VERSION = "stage7_training_backfill_v0"
BACKTEST_CALIBRATION_VERSION = "uncalibrated_v0"


@dataclass(frozen=True)
class BackfillSummary:
    scored_predictions: int
    training_matches_seen: int
    prediction_run_id: str


def backfill_historical_scored_predictions(
    db: Session,
    *,
    as_of: datetime | None = None,
    limit: int | None = None,
) -> BackfillSummary:
    as_of = _ensure_utc(as_of or datetime.now(timezone.utc))
    matches = db.scalars(
        select(Match)
        .where(
            Match.target_wdl.in_(("H", "D", "A")),
            Match.kickoff_at < as_of,
        )
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).all()
    if limit is not None:
        matches = matches[-limit:]

    run = _backtest_run(db, as_of=as_of)
    elo_model = EloModel()
    scored = 0
    for match in matches:
        if match.target_wdl not in {"H", "D", "A"}:
            continue
        predicted_at = _ensure_utc(match.kickoff_at) - timedelta(hours=2)
        probabilities = elo_model.predict(
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            is_neutral_site=match.is_neutral_site,
        )
        triplet = ProbabilityTriplet(
            probabilities.p_home,
            probabilities.p_draw,
            probabilities.p_away,
        )
        prediction = _prediction_row(
            db,
            run=run,
            match=match,
            predicted_at=predicted_at,
        )
        prediction.model_version = BACKTEST_MODEL_VERSION
        prediction.feature_version = BACKTEST_FEATURE_VERSION
        prediction.calibration_version = BACKTEST_CALIBRATION_VERSION
        prediction.prediction_type = "historical_backtest"
        prediction.raw_p_home = probabilities.p_home
        prediction.raw_p_draw = probabilities.p_draw
        prediction.raw_p_away = probabilities.p_away
        prediction.p_home = probabilities.p_home
        prediction.p_draw = probabilities.p_draw
        prediction.p_away = probabilities.p_away
        prediction.predicted_class = predicted_class_for(probabilities)
        prediction.confidence = confidence_for(probabilities)
        prediction.entropy = entropy_for(probabilities)
        prediction.is_calibrated = False
        prediction.status = "scored"
        prediction.result_wdl = match.target_wdl
        prediction.log_loss = log_loss(triplet, match.target_wdl)
        prediction.brier_score = multiclass_brier_score(triplet, match.target_wdl)
        prediction.ranked_probability_score = ranked_probability_score(triplet, match.target_wdl)
        scored += 1
        elo_model.update_from_result(
            home_team_id=match.home_team_id,
            away_team_id=match.away_team_id,
            target_wdl=match.target_wdl,
            is_neutral_site=match.is_neutral_site,
        )

    run.status = "completed"
    run.completed_at = as_of
    run.metadata_json = {
        "matches_seen": len(matches),
        "scored_predictions": scored,
        "model_family": "elo_prior_backtest",
        "leakage_guard": "prediction uses Elo state before each match result is applied",
    }
    db.commit()
    return BackfillSummary(
        scored_predictions=scored,
        training_matches_seen=len(matches),
        prediction_run_id=run.id,
    )


def _backtest_run(db: Session, *, as_of: datetime) -> PredictionRun:
    run_id = stable_entity_id(
        "run",
        BACKTEST_MODEL_VERSION,
        BACKTEST_FEATURE_VERSION,
        readable="historical_backtest",
    )
    run = db.get(PredictionRun, run_id)
    if run is None:
        run = PredictionRun(id=run_id)
        db.add(run)
    run.model_version = BACKTEST_MODEL_VERSION
    run.feature_version = BACKTEST_FEATURE_VERSION
    run.calibration_version = BACKTEST_CALIBRATION_VERSION
    run.started_at = as_of
    run.completed_at = None
    run.status = "running"
    run.metadata_json = {}
    return run


def _prediction_row(
    db: Session,
    *,
    run: PredictionRun,
    match: Match,
    predicted_at: datetime,
) -> MatchPrediction:
    prediction_id = stable_entity_id(
        "pred",
        match.id,
        BACKTEST_MODEL_VERSION,
        readable=match.id,
    )
    prediction = db.get(MatchPrediction, prediction_id)
    if prediction is None:
        prediction = MatchPrediction(id=prediction_id, match_id=match.id)
        db.add(prediction)
    prediction.prediction_run_id = run.id
    prediction.predicted_at = predicted_at
    return prediction


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
