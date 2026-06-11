from datetime import datetime, timezone
from math import log

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import Match, MatchPrediction, ModelMetric
from app.predictions.service import run_prediction_snapshots


def test_score_completed_predictions_updates_only_result_and_metric_fields(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    prediction = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    match = db_session.get(Match, prediction.match_id)
    assert match is not None
    match.status = "final"
    match.home_score_ft = 2
    match.away_score_ft = 0
    match.target_wdl = "H"
    db_session.commit()
    db_session.refresh(prediction)
    original_snapshot = (
        prediction.p_home,
        prediction.p_draw,
        prediction.p_away,
        prediction.predicted_at,
        prediction.prediction_run_id,
        prediction.model_version,
        prediction.feature_version,
        prediction.calibration_version,
    )

    summary = score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    db_session.refresh(prediction)
    assert summary.scored_predictions == 1
    assert (
        prediction.p_home,
        prediction.p_draw,
        prediction.p_away,
        prediction.predicted_at,
        prediction.prediction_run_id,
        prediction.model_version,
        prediction.feature_version,
        prediction.calibration_version,
    ) == original_snapshot
    assert prediction.result_wdl == "H"
    assert prediction.status == "scored"
    assert prediction.log_loss == pytest.approx(-log(prediction.p_home))


def test_score_completed_predictions_persists_active_and_baseline_metrics(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    predictions = db_session.scalars(select(MatchPrediction)).all()
    for index, prediction in enumerate(predictions):
        match = db_session.get(Match, prediction.match_id)
        assert match is not None
        match.status = "final"
        match.home_score_ft = 1 if index != 1 else 0
        match.away_score_ft = 0 if index != 1 else 1
        match.target_wdl = "H" if index != 1 else "A"
    db_session.commit()

    summary = score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    metrics = db_session.scalars(select(ModelMetric)).all()
    model_keys = {metric.model_key for metric in metrics}
    metric_names = {metric.metric_name for metric in metrics}

    assert summary.scored_predictions == len(predictions)
    assert model_keys == {"active_model", "elo_only", "poisson_only"}
    assert {"log_loss", "brier_score", "ranked_probability_score"}.issubset(metric_names)
    for metric in metrics:
        assert metric.sample_count == len(predictions)
        assert metric.metric_value >= 0
