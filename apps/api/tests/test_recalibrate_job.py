from datetime import datetime, timedelta, timezone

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
