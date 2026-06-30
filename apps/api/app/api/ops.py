from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.data_health import source_health_payload
from app.api.model import calibration_mismatch, latest_prediction_run
from app.db import get_db
from app.jobs.history import count_stale_started_jobs
from app.models import MatchPrediction
from app.predictions.service import cleanup_duplicate_current_predictions

router = APIRouter(tags=["ops"])


@router.get("/ops/readiness")
def get_ops_readiness(db: Session = Depends(get_db)) -> dict[str, object]:
    generated_at = datetime.now(timezone.utc)
    cleaned_duplicate_count = cleanup_duplicate_current_predictions(db)
    if cleaned_duplicate_count:
        db.commit()
    duplicate_count = duplicate_current_prediction_count(db)
    stale_job_count = count_stale_started_jobs(db, now=generated_at)
    mismatch = calibration_mismatch(latest_prediction_run(db), db)
    source_health = source_health_payload(db)
    source_problem_count = source_health_problem_count(source_health)
    source_caveat_count = source_health_caveat_count(source_health)

    checks = [
        readiness_check(
            code="duplicate_current_predictions",
            blocked=duplicate_count > 0,
            message=(
                f"{duplicate_count} duplicate current prediction snapshot(s) exist."
                if duplicate_count
                else (
                    f"Cleaned {cleaned_duplicate_count} duplicate current prediction snapshot(s)."
                    if cleaned_duplicate_count
                    else "Current predictions are unique per match and type."
                )
            ),
            count=duplicate_count,
            cleaned_count=cleaned_duplicate_count,
        ),
        readiness_check(
            code="stale_started_jobs",
            blocked=stale_job_count > 0,
            message=(
                f"{stale_job_count} queued, started, or retry job(s) are older than the TTL."
                if stale_job_count
                else "No stale queued, started, or retry jobs are present."
            ),
            count=stale_job_count,
        ),
        readiness_check(
            code="calibration_mismatch",
            blocked=mismatch.is_mismatch,
            message=mismatch.message,
        ),
        readiness_check(
            code="source_health",
            blocked=source_problem_count > 0,
            message=(
                f"{source_problem_count} readiness-blocking source status row(s) need attention."
                if source_problem_count
                else (
                    f"All readiness-blocking sources are healthy; "
                    f"{source_caveat_count} optional source caveat(s) are visible."
                    if source_caveat_count
                    else "All readiness-blocking source status rows are healthy."
                )
            ),
            count=source_problem_count,
        ),
    ]
    blocked = any(check["status"] == "blocked" for check in checks)
    return {
        "generated_at": generated_at,
        "status": "blocked" if blocked else "ready",
        "checks": checks,
        "summary": {
            "duplicate_current_predictions": duplicate_count,
            "duplicate_current_predictions_cleaned": cleaned_duplicate_count,
            "stale_started_jobs": stale_job_count,
            "calibration_mismatch": mismatch.is_mismatch,
            "source_health_problems": source_problem_count,
            "source_health_caveats": source_caveat_count,
            "source_health_status": source_health["health_status"],
        },
    }


def readiness_check(
    *,
    code: str,
    blocked: bool,
    message: str,
    count: int | None = None,
    cleaned_count: int | None = None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "code": code,
        "status": "blocked" if blocked else "passed",
        "message": message,
    }
    if count is not None:
        payload["count"] = count
    if cleaned_count is not None:
        payload["cleaned_count"] = cleaned_count
    return payload


def duplicate_current_prediction_count(db: Session) -> int:
    grouped = (
        select(
            MatchPrediction.match_id.label("match_id"),
            MatchPrediction.prediction_type.label("prediction_type"),
            func.count().label("current_count"),
        )
        .where(
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
        )
        .group_by(MatchPrediction.match_id, MatchPrediction.prediction_type)
        .having(func.count() > 1)
        .subquery()
    )
    counts = db.scalars(select(grouped.c.current_count)).all()
    return sum(int(count) - 1 for count in counts)


def source_health_problem_count(source_health: dict[str, object]) -> int:
    sources = source_health.get("sources")
    if not isinstance(sources, list):
        return 0
    if any(
        isinstance(source, dict) and "readiness_blocking" in source
        for source in sources
    ):
        return sum(
            1
            for source in sources
            if isinstance(source, dict) and source.get("readiness_blocking") is True
        )
    return sum(
        1
        for source in sources
        if isinstance(source, dict) and source.get("status") != "healthy"
    )


def source_health_caveat_count(source_health: dict[str, object]) -> int:
    summary = source_health.get("summary")
    if isinstance(summary, dict):
        count = summary.get("caveat_count")
        if isinstance(count, int):
            return count
    sources = source_health.get("sources")
    if not isinstance(sources, list):
        return 0
    return sum(
        1
        for source in sources
        if isinstance(source, dict) and source.get("readiness_impact") == "optional_caveat"
    )
