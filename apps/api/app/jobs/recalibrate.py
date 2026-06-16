from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.models import CalibrationRun, Match, MatchPrediction
from wc26.evaluation.metrics import CalibrationRecord, ProbabilityTriplet
from wc26.models.calibrator import RollingCalibrator


@dataclass(frozen=True)
class RecalibrationResult:
    calibration_run_id: str
    calibration_version: str
    is_trained: bool
    sample_count: int
    warning: str | None


def fit_rolling_calibrator(
    db: Session,
    *,
    as_of: datetime | None = None,
    min_samples: int = 500,
    window_size: int = 3000,
) -> RecalibrationResult:
    as_of = _ensure_utc(as_of or datetime.now(timezone.utc))
    scored_predictions = db.scalars(
        select(MatchPrediction)
        .join(Match, MatchPrediction.match_id == Match.id)
        .where(
            MatchPrediction.status == "scored",
            MatchPrediction.result_wdl.is_not(None),
            MatchPrediction.predicted_at < as_of,
        )
        .order_by(MatchPrediction.predicted_at.asc(), MatchPrediction.id.asc())
    ).all()
    latest_by_match_id: dict[str, MatchPrediction] = {}
    excluded_post_kickoff_rows = 0
    for prediction in scored_predictions:
        if _ensure_utc(prediction.predicted_at) >= _ensure_utc(prediction.match.kickoff_at):
            excluded_post_kickoff_rows += 1
            continue
        latest_by_match_id[prediction.match_id] = prediction

    predictions = sorted(
        latest_by_match_id.values(),
        key=lambda prediction: (
            _ensure_utc(prediction.predicted_at),
            prediction.id,
        ),
    )
    records = [
        CalibrationRecord(
            ProbabilityTriplet(prediction.p_home, prediction.p_draw, prediction.p_away),
            prediction.result_wdl,  # type: ignore[arg-type]
        )
        for prediction in predictions
    ]
    calibrator = RollingCalibrator(min_samples=min_samples, window_size=window_size)
    fit_result = calibrator.fit(records)
    calibration_version = (
        f"cal_{as_of.strftime('%Y%m%d_%H%M%S')}"
        if fit_result.is_trained
        else "uncalibrated_v0"
    )
    run_id = stable_entity_id(
        "calibration",
        calibration_version,
        str(min_samples),
        str(window_size),
        as_of.isoformat(),
        readable=calibration_version,
    )
    calibration_run = CalibrationRun(
        id=run_id,
        calibration_version=calibration_version,
        started_at=as_of,
        completed_at=as_of,
        status="completed",
        window_size=window_size,
        min_samples=min_samples,
        sample_count=fit_result.sample_count,
        warning=fit_result.warning,
        parameters_json={
            "biases": list(calibrator.biases),
            "min_samples": min_samples,
            "window_size": window_size,
            "selection_policy": "latest_pre_kickoff_per_match",
            "scored_rows_seen": len(scored_predictions),
            "unique_matches_selected": len(predictions),
            "excluded_post_kickoff_rows": excluded_post_kickoff_rows,
            "probability_basis": "stored_final",
        },
    )
    db.merge(calibration_run)
    db.commit()
    return RecalibrationResult(
        calibration_run_id=run_id,
        calibration_version=calibration_version,
        is_trained=fit_result.is_trained,
        sample_count=fit_result.sample_count,
        warning=fit_result.warning,
    )


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
