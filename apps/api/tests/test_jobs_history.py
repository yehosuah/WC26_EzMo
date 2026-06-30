from datetime import datetime, timedelta, timezone

from app.jobs import history
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.jobs.history import (
    record_task_enqueued,
    record_task_failure,
    record_task_started,
    record_task_success,
)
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


def test_record_task_enqueued_is_idempotent_when_worker_already_started(
    db_session: Session,
) -> None:
    started_at = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    api_recorded_at = datetime(2026, 6, 10, 12, 0, 1, tzinfo=timezone.utc)

    record_task_started(
        "race-task-1",
        "wc26.run_predictions",
        args=[],
        kwargs={},
        db=db_session,
        now=started_at,
    )
    record_task_enqueued(
        "race-task-1",
        "wc26.run_predictions",
        args=[],
        kwargs={},
        action_key="run-predictions",
        label="Run predictions",
        triggered_by="local_api",
        db=db_session,
        now=api_recorded_at,
    )

    assert db_session.scalar(select(func.count()).select_from(JobRun)) == 1
    run = db_session.get(JobRun, "race-task-1")
    assert run is not None
    assert run.status == "started"
    assert run.action_key == "run-predictions"
    assert run.triggered_by == "local_api"
    assert run.started_at is not None
    assert as_utc(run.started_at) == started_at


def test_record_task_started_is_idempotent_when_api_already_enqueued(
    db_session: Session,
) -> None:
    enqueued_at = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    started_at = datetime(2026, 6, 10, 12, 0, 1, tzinfo=timezone.utc)

    record_task_enqueued(
        "api-first-race-task",
        "wc26.run_predictions",
        args=[],
        kwargs={},
        action_key="run-predictions",
        label="Run predictions",
        triggered_by="local_api",
        db=db_session,
        now=enqueued_at,
    )
    record_task_started(
        "api-first-race-task",
        "wc26.run_predictions",
        args=["from-worker"],
        kwargs={"source": "signal"},
        db=db_session,
        now=started_at,
    )

    assert db_session.scalar(select(func.count()).select_from(JobRun)) == 1
    run = db_session.get(JobRun, "api-first-race-task")
    assert run is not None
    assert run.status == "started"
    assert run.action_key == "run-predictions"
    assert run.label == "Run predictions"
    assert run.triggered_by == "local_api"
    assert run.args_json == ["from-worker"]
    assert run.kwargs_json == {"source": "signal"}
    assert as_utc(run.enqueued_at) == enqueued_at
    assert run.started_at is not None
    assert as_utc(run.started_at) == started_at


def test_record_task_started_uses_conflict_update(db_session: Session) -> None:
    statements: list[str] = []
    bind = db_session.get_bind()

    def capture_sql(*args) -> None:
        statements.append(str(args[2]))

    event.listen(bind, "before_cursor_execute", capture_sql)
    try:
        record_task_started(
            "started-upsert-task",
            "wc26.run_predictions",
            db=db_session,
            now=datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc),
        )
    finally:
        event.remove(bind, "before_cursor_execute", capture_sql)

    assert any("ON CONFLICT" in statement.upper() for statement in statements)


def test_cleanup_stale_started_jobs_fails_old_running_statuses(db_session: Session) -> None:
    now = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
    stale_time = now - timedelta(minutes=31)
    fresh_time = now - timedelta(minutes=29)

    record_task_enqueued(
        "queued-stale",
        "wc26.sync_results",
        db=db_session,
        now=stale_time,
    )
    record_task_started(
        "started-stale",
        "wc26.run_predictions",
        db=db_session,
        now=stale_time,
    )
    retry_run = JobRun(
        task_id="retry-stale",
        task_name="wc26.recalibrate",
        action_key="recalibrate",
        label="Recalibrate",
        status="retry",
        enqueued_at=stale_time - timedelta(minutes=1),
        started_at=stale_time,
        args_json=[],
        kwargs_json={},
        result_json={},
        triggered_by="celery",
    )
    db_session.add(retry_run)
    record_task_started(
        "started-fresh",
        "wc26.score_predictions",
        db=db_session,
        now=fresh_time,
    )

    changed = history.cleanup_stale_started_jobs(db_session, now=now, ttl_minutes=30)

    assert changed == 3
    for task_id in ("queued-stale", "started-stale", "retry-stale"):
        run = db_session.get(JobRun, task_id)
        assert run is not None
        assert run.status == "failed"
        assert run.completed_at is not None
        assert as_utc(run.completed_at) == now
        assert run.duration_ms is not None
        assert run.duration_ms > 0
        assert run.error_message is not None
        assert "stale" in run.error_message.lower()

    fresh = db_session.get(JobRun, "started-fresh")
    assert fresh is not None
    assert fresh.status == "started"
    assert fresh.completed_at is None
