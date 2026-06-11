from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.jobs.history import record_task_failure, record_task_started, record_task_success
from app.models import JobRun


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def test_job_history_records_task_lifecycle(db_session: Session) -> None:
    started_at = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    completed_at = datetime(2026, 6, 10, 12, 0, 3, tzinfo=timezone.utc)

    record_task_started(
        "sync-task-1",
        "wc26.sync_results",
        args=[],
        kwargs={},
        db=db_session,
        now=started_at,
    )
    record_task_success(
        "sync-task-1",
        "wc26.sync_results",
        {"records_updated": 218},
        db=db_session,
        now=completed_at,
    )

    run = db_session.get(JobRun, "sync-task-1")
    assert run is not None
    assert run.status == "success"
    assert run.label == "Sync results"
    assert run.started_at is not None
    assert run.completed_at is not None
    assert as_utc(run.started_at) == started_at
    assert as_utc(run.completed_at) == completed_at
    assert run.duration_ms == 3_000
    assert run.result_json == {"records_updated": 218}


def test_job_history_records_failures(db_session: Session) -> None:
    started_at = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    failed_at = datetime(2026, 6, 10, 12, 0, 2, tzinfo=timezone.utc)

    record_task_started(
        "predict-task-1",
        "wc26.run_predictions",
        args=[],
        kwargs={},
        db=db_session,
        now=started_at,
    )
    record_task_failure(
        "predict-task-1",
        "wc26.run_predictions",
        RuntimeError("database unavailable"),
        traceback="stack trace",
        db=db_session,
        now=failed_at,
    )

    run = db_session.get(JobRun, "predict-task-1")
    assert run is not None
    assert run.status == "failed"
    assert run.duration_ms == 2_000
    assert run.error_message == "database unavailable"
    assert run.result_json["traceback"] == "stack trace"
