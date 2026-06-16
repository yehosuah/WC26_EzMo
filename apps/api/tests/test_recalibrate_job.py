from datetime import datetime, timedelta, timezone
from math import log

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.recalibrate import fit_rolling_calibrator
from app.models import CalibrationRun, Match, MatchPrediction
from app.predictions.service import run_prediction_snapshots


def test_fit_rolling_calibrator_uses_only_prior_scored_predictions(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    predictions = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.id.asc())
    ).all()
    cutoff = datetime(2026, 6, 15, 12, tzinfo=timezone.utc)
    for index, prediction in enumerate(predictions):
        prediction.status = "scored"
        prediction.result_wdl = "H" if index < 2 else "A"
        prediction.log_loss = 0.5
        prediction.brier_score = 0.4
        prediction.ranked_probability_score = 0.3
        prediction.predicted_at = cutoff - timedelta(days=index + 1) if index < 2 else cutoff
        match = db_session.get(Match, prediction.match_id)
        assert match is not None
        match.status = "final"
        match.target_wdl = prediction.result_wdl
    db_session.commit()

    result = fit_rolling_calibrator(
        db_session,
        as_of=cutoff,
        min_samples=2,
        window_size=10,
    )

    calibration_run = db_session.get(CalibrationRun, result.calibration_run_id)
    assert calibration_run is not None
    assert result.is_trained is True
    assert result.sample_count == 2
    assert calibration_run.sample_count == 2
    assert calibration_run.warning is None
    assert "biases" in calibration_run.parameters_json


def test_fit_rolling_calibrator_warns_when_history_is_insufficient(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    result = fit_rolling_calibrator(
        db_session,
        as_of=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
        min_samples=5,
        window_size=10,
    )

    assert result.is_trained is False
    assert result.sample_count == 0
    assert result.warning == "insufficient_prior_history"


def test_fit_rolling_calibrator_deduplicates_to_latest_pre_kickoff_snapshot(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    first_run_at = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
    second_run_at = datetime(2026, 6, 11, 12, tzinfo=timezone.utc)
    run_prediction_snapshots(db_session, predicted_at=first_run_at)
    run_prediction_snapshots(db_session, predicted_at=second_run_at)

    match = db_session.scalars(
        select(Match)
        .where(Match.status == "scheduled", Match.kickoff_at > second_run_at)
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None
    predictions = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id == match.id)
        .order_by(MatchPrediction.predicted_at.asc())
    ).all()
    assert len(predictions) == 2

    match.status = "final"
    match.target_wdl = "A"
    match.home_score_ft = 0
    match.away_score_ft = 1
    predictions[0].status = "scored"
    predictions[0].result_wdl = "A"
    predictions[0].p_home = 0.90
    predictions[0].p_draw = 0.05
    predictions[0].p_away = 0.05
    predictions[1].status = "scored"
    predictions[1].result_wdl = "A"
    predictions[1].p_home = 0.10
    predictions[1].p_draw = 0.10
    predictions[1].p_away = 0.80
    db_session.commit()

    result = fit_rolling_calibrator(
        db_session,
        as_of=datetime(2026, 6, 15, 12, tzinfo=timezone.utc),
        min_samples=1,
        window_size=10,
    )

    calibration_run = db_session.get(CalibrationRun, result.calibration_run_id)
    assert calibration_run is not None
    assert result.sample_count == 1
    assert calibration_run.parameters_json["scored_rows_seen"] == 2
    assert calibration_run.parameters_json["unique_matches_selected"] == 1
    assert calibration_run.parameters_json["probability_basis"] == "stored_final"
    assert calibration_run.parameters_json["selection_policy"] == "latest_pre_kickoff_per_match"
    assert calibration_run.parameters_json["biases"][2] == pytest.approx(log(1.0 / 0.80))


def test_fit_rolling_calibrator_excludes_post_kickoff_scored_snapshots(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    predicted_at = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
    run_prediction_snapshots(db_session, predicted_at=predicted_at)
    prediction = db_session.scalars(select(MatchPrediction)).first()
    assert prediction is not None
    match = db_session.get(Match, prediction.match_id)
    assert match is not None

    match.status = "final"
    match.target_wdl = "H"
    match.home_score_ft = 1
    match.away_score_ft = 0
    prediction.status = "scored"
    prediction.result_wdl = "H"
    prediction.predicted_at = match.kickoff_at + timedelta(minutes=1)
    db_session.commit()

    result = fit_rolling_calibrator(
        db_session,
        as_of=match.kickoff_at + timedelta(days=1),
        min_samples=1,
        window_size=10,
    )

    calibration_run = db_session.get(CalibrationRun, result.calibration_run_id)
    assert calibration_run is not None
    assert result.sample_count == 0
    assert result.warning == "insufficient_prior_history"
    assert calibration_run.parameters_json["scored_rows_seen"] == 1
    assert calibration_run.parameters_json["excluded_post_kickoff_rows"] == 1
