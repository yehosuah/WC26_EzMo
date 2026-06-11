from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import (
    CalibrationRun,
    DataQualityIssue,
    Lineup,
    Match,
    MatchPrediction,
    PlayerValue,
    SourceSyncRun,
    TeamRating,
)
from app.schemas import (
    DataHealthJobStatus,
    DataHealthResponse,
    DataHealthSourceStatus,
    DataHealthSummary,
    DataQualityWarning,
)

router = APIRouter(tags=["data-health"])

HealthStatus = str


@router.get("/data-health", response_model=DataHealthResponse)
def get_data_health(db: Session = Depends(get_db)) -> DataHealthResponse:
    generated_at = datetime.now(timezone.utc)
    scheduled_matches = db.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).all()
    completed_matches = db.scalars(select(Match).where(Match.status == "final")).all()
    predictions = db.scalars(select(MatchPrediction)).all()
    predicted_match_ids = {prediction.match_id for prediction in predictions}
    missing_predictions = sum(1 for match in scheduled_matches if match.id not in predicted_match_ids)
    unscored_predictions = sum(
        1
        for prediction in predictions
        if prediction.match.status == "final"
        and prediction.match.target_wdl is not None
        and prediction.result_wdl is None
    )
    open_issues = db.scalar(
        select(func.count())
        .select_from(DataQualityIssue)
        .where(DataQualityIssue.status != "resolved")
    ) or 0
    unmatched_teams = db.scalar(
        select(func.count())
        .select_from(DataQualityIssue)
        .where(
            DataQualityIssue.status != "resolved",
            DataQualityIssue.code == "unmatched_team",
        )
    ) or 0
    unmatched_players = db.scalar(
        select(func.count())
        .select_from(DataQualityIssue)
        .where(
            DataQualityIssue.status != "resolved",
            DataQualityIssue.code == "unmatched_player",
        )
    ) or 0
    summary = DataHealthSummary(
        fixtures_total=count_rows(db, Match),
        scheduled_matches=len(scheduled_matches),
        completed_matches=len(completed_matches),
        predictions_total=len(predictions),
        missing_predictions=missing_predictions,
        unscored_predictions=unscored_predictions,
        unmatched_teams=unmatched_teams,
        unmatched_players=unmatched_players,
        open_issues=open_issues,
    )
    checks = data_health_checks(summary)
    source_statuses = [
        source_status(
            db,
            source_key="fixture_sync",
            source_type="fixtures",
            fallback_records=summary.fixtures_total,
            fallback_message="Normalized fixture/result rows are present.",
        ),
        source_status(
            db,
            source_key="result_sync",
            source_type="results",
            fallback_records=summary.completed_matches,
            fallback_message="Completed result rows are present.",
        ),
        source_status(
            db,
            source_key="lineup_sync",
            source_type="lineups",
            fallback_records=count_rows(db, Lineup),
            fallback_message="Lineup rows are present.",
        ),
        source_status(
            db,
            source_key="player_value_sync",
            source_type="player_values",
            fallback_records=count_rows(db, PlayerValue),
            fallback_message="Player value rows are present.",
        ),
        source_status(
            db,
            source_key="elo_sync",
            source_type="ratings",
            fallback_records=count_rows(db, TeamRating),
            fallback_message="No persisted team rating feed has been synced yet.",
        ),
    ]
    job_statuses = [
        DataHealthJobStatus(
            job_key="prediction_jobs",
            status="healthy" if summary.missing_predictions == 0 else "warning",
            last_success_at=latest_prediction_time(predictions),
            last_attempt_at=latest_prediction_time(predictions),
            message=(
                "Scheduled matches have stored prediction snapshots."
                if summary.missing_predictions == 0
                else "One or more scheduled matches are missing prediction snapshots."
            ),
        ),
        DataHealthJobStatus(
            job_key="calibration_jobs",
            status="healthy" if latest_calibration_run(db) is not None else "warning",
            last_success_at=latest_calibration_run(db).completed_at
            if latest_calibration_run(db) is not None
            else None,
            last_attempt_at=latest_calibration_run(db).started_at
            if latest_calibration_run(db) is not None
            else None,
            message=(
                "A calibration run is stored."
                if latest_calibration_run(db) is not None
                else "No calibration job run is stored yet."
            ),
        ),
    ]
    return DataHealthResponse(
        generated_at=generated_at,
        health_status=overall_health(checks, source_statuses, job_statuses),
        summary=summary,
        source_statuses=source_statuses,
        job_statuses=job_statuses,
        checks=checks,
    )


def count_rows(db: Session, model: type[object]) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


def latest_sync_run(db: Session, source_key: str) -> SourceSyncRun | None:
    return db.scalars(
        select(SourceSyncRun)
        .where(SourceSyncRun.source_key == source_key)
        .order_by(SourceSyncRun.started_at.desc(), SourceSyncRun.id.asc())
    ).first()


def source_status(
    db: Session,
    *,
    source_key: str,
    source_type: str,
    fallback_records: int,
    fallback_message: str,
) -> DataHealthSourceStatus:
    run = latest_sync_run(db, source_key)
    if run is not None:
        return DataHealthSourceStatus(
            source_key=source_key,
            source_type=source_type,
            status=status_for_sync_run(run),
            last_success_at=run.completed_at if run.status == "success" else None,
            last_attempt_at=run.started_at,
            records_seen=run.records_seen,
            message=run.error_message or f"Latest {source_key} run status: {run.status}.",
        )
    return DataHealthSourceStatus(
        source_key=source_key,
        source_type=source_type,
        status="healthy" if fallback_records > 0 else "warning",
        last_success_at=None,
        last_attempt_at=None,
        records_seen=fallback_records,
        message=fallback_message,
    )


def status_for_sync_run(run: SourceSyncRun) -> HealthStatus:
    if run.status == "success":
        return "healthy"
    if run.status in {"running", "partial"}:
        return "warning"
    return "broken"


def latest_prediction_time(predictions: list[MatchPrediction]) -> datetime | None:
    if not predictions:
        return None
    return max(prediction.predicted_at for prediction in predictions)


def latest_calibration_run(db: Session) -> CalibrationRun | None:
    return db.scalars(
        select(CalibrationRun).order_by(CalibrationRun.started_at.desc(), CalibrationRun.id.asc())
    ).first()


def data_health_checks(summary: DataHealthSummary) -> list[DataQualityWarning]:
    checks: list[DataQualityWarning] = []
    if summary.fixtures_total == 0:
        checks.append(
            DataQualityWarning(
                severity="critical",
                code="missing_fixtures",
                message="No normalized fixtures are stored.",
            )
        )
    if summary.missing_predictions:
        checks.append(
            DataQualityWarning(
                severity="warning",
                code="missing_predictions",
                message=f"{summary.missing_predictions} scheduled match(es) are missing prediction snapshots.",
            )
        )
    if summary.unscored_predictions:
        checks.append(
            DataQualityWarning(
                severity="warning",
                code="unscored_predictions",
                message=f"{summary.unscored_predictions} final prediction snapshot(s) still need scoring.",
            )
        )
    if summary.unmatched_teams:
        checks.append(
            DataQualityWarning(
                severity="warning",
                code="unmatched_teams",
                message=f"{summary.unmatched_teams} team mapping issue(s) are open.",
            )
        )
    if summary.unmatched_players:
        checks.append(
            DataQualityWarning(
                severity="warning",
                code="unmatched_players",
                message=f"{summary.unmatched_players} player mapping issue(s) are open.",
            )
        )
    return checks


def overall_health(
    checks: list[DataQualityWarning],
    source_statuses: list[DataHealthSourceStatus],
    job_statuses: list[DataHealthJobStatus],
) -> HealthStatus:
    statuses = [source.status for source in source_statuses] + [job.status for job in job_statuses]
    severities = [check.severity for check in checks]
    if "broken" in statuses or "critical" in severities:
        return "broken"
    if "warning" in statuses or "warning" in severities:
        return "warning"
    if "stale" in statuses:
        return "stale"
    return "healthy"
