from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from celery import signals
from fastapi.encoders import jsonable_encoder
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import JobRun


@dataclass(frozen=True)
class JobDefinition:
    task_name: str
    label: str
    action_key: str | None = None
    description: str = ""
    args: list[Any] = field(default_factory=list)
    kwargs: dict[str, Any] = field(default_factory=dict)
    rerunnable: bool = False


JOB_DEFINITIONS: dict[str, JobDefinition] = {
    "wc26.seed_worldcup": JobDefinition(
        task_name="wc26.seed_worldcup",
        action_key="seed-worldcup",
        label="Seed World Cup",
        description="Reload World Cup fixture and model bootstrap data.",
    ),
    "wc26.sync_source": JobDefinition(
        task_name="wc26.sync_source",
        action_key="sync-source",
        label="Sync source",
        description="Run a named source sync adapter.",
    ),
    "wc26.refresh_worldcup_results": JobDefinition(
        task_name="wc26.refresh_worldcup_results",
        action_key="refresh-worldcup-results",
        label="Refresh World Cup results",
        description="Fetch latest World Cup raw data, sync results, score completed predictions, and refresh current predictions.",
        rerunnable=True,
    ),
    "wc26.refresh_all_sources": JobDefinition(
        task_name="wc26.refresh_all_sources",
        action_key="refresh-all-sources",
        label="Refresh all sources",
        description="Fetch all Stage 7 sources, sync source adapters, reseed model data, recalibrate, and refresh predictions.",
        rerunnable=True,
    ),
    "wc26.sync_fixtures": JobDefinition(
        task_name="wc26.sync_fixtures",
        action_key="sync-fixtures",
        label="Sync fixtures",
        description="Refresh fixture schedules from configured sources.",
    ),
    "wc26.sync_results": JobDefinition(
        task_name="wc26.sync_results",
        action_key="sync-results",
        label="Sync results",
        description="Refresh completed match results from configured sources.",
        rerunnable=True,
    ),
    "wc26.sync_lineups": JobDefinition(
        task_name="wc26.sync_lineups",
        action_key="sync-lineups",
        label="Sync lineups",
        description="Refresh lineup and player availability inputs.",
    ),
    "wc26.sync_player_values": JobDefinition(
        task_name="wc26.sync_player_values",
        action_key="sync-player-values",
        label="Sync player values",
        description="Refresh player market value inputs.",
    ),
    "wc26.sync_ratings": JobDefinition(
        task_name="wc26.sync_ratings",
        action_key="sync-ratings",
        label="Sync ratings",
        description="Refresh team rating inputs.",
    ),
    "wc26.run_predictions": JobDefinition(
        task_name="wc26.run_predictions",
        action_key="run-predictions",
        label="Run predictions",
        description="Rebuild prediction snapshots for the current slate.",
        rerunnable=True,
    ),
    "wc26.score_predictions": JobDefinition(
        task_name="wc26.score_predictions",
        action_key="score-predictions",
        label="Score predictions",
        description="Score completed predictions against known results.",
    ),
    "wc26.recalibrate": JobDefinition(
        task_name="wc26.recalibrate",
        action_key="recalibrate",
        label="Recalibrate",
        description="Fit the latest rolling calibrator from scored predictions.",
        rerunnable=True,
    ),
    "wc26.evaluate_feature_blender": JobDefinition(
        task_name="wc26.evaluate_feature_blender",
        action_key="evaluate-feature-blender",
        label="Evaluate feature blender",
        description="Run walk-forward feature selection against the fixed blend baseline.",
        rerunnable=True,
    ),
    "wc26.build_training_dataset": JobDefinition(
        task_name="wc26.build_training_dataset",
        action_key="build-training-dataset",
        label="Build training dataset",
        description="Materialize the current training dataset contract artifact.",
        rerunnable=True,
    ),
    "wc26.train_candidate_model": JobDefinition(
        task_name="wc26.train_candidate_model",
        action_key="train-candidate-model",
        label="Train candidate model",
        description="Train a candidate LightGBM plus blender-v2 artifact set without promoting it.",
        rerunnable=True,
    ),
    "wc26.evaluate_candidate_model": JobDefinition(
        task_name="wc26.evaluate_candidate_model",
        action_key="evaluate-candidate-model",
        label="Evaluate candidate model",
        description="Evaluate the latest candidate artifact set against baseline registry metrics.",
        rerunnable=True,
    ),
    "wc26.promote_model": JobDefinition(
        task_name="wc26.promote_model",
        action_key="promote-model",
        label="Promote model",
        description="Manually promote the latest compatible candidate artifact set.",
        rerunnable=True,
    ),
    "wc26.train_evaluate_promote_model": JobDefinition(
        task_name="wc26.train_evaluate_promote_model",
        action_key="train-evaluate-promote-model",
        label="Train, evaluate, promote",
        description="Run the ordered model lifecycle pipeline and refresh predictions after a successful promotion.",
        rerunnable=True,
    ),
    "wc26.run_model_monitoring_checks": JobDefinition(
        task_name="wc26.run_model_monitoring_checks",
        action_key="run-model-monitoring-checks",
        label="Run model monitoring",
        description="Persist drift and calibration monitoring alerts from current model windows.",
        rerunnable=True,
    ),
    "wc26.rollback_model": JobDefinition(
        task_name="wc26.rollback_model",
        action_key="rollback-model",
        label="Rollback model",
        description="Manually restore the previous promoted blender-v2 artifact.",
        kwargs={"model_key": "blender_v2"},
        rerunnable=True,
    ),
}

RERUN_ACTIONS = {
    definition.action_key: definition
    for definition in JOB_DEFINITIONS.values()
    if definition.rerunnable and definition.action_key is not None
}

STALE_JOB_STATUSES = {"queued", "started", "retry"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def definition_for_task(task_name: str) -> JobDefinition | None:
    return JOB_DEFINITIONS.get(task_name)


def _json_value(value: Any) -> Any:
    return jsonable_encoder(value)


def _json_dict(value: Any) -> dict[str, Any]:
    encoded = _json_value(value)
    return encoded if isinstance(encoded, dict) else {"value": encoded}


def _with_session(db: Session | None, write: Callable[[Session], JobRun]) -> JobRun:
    if db is not None:
        run = write(db)
        db.flush()
        return run
    with SessionLocal() as session:
        run = write(session)
        session.commit()
        session.refresh(run)
        return run


def _duration_ms(started_at: datetime | None, completed_at: datetime) -> int | None:
    if started_at is None:
        return None
    if started_at.tzinfo is None and completed_at.tzinfo is not None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    if completed_at.tzinfo is None and started_at.tzinfo is not None:
        completed_at = completed_at.replace(tzinfo=timezone.utc)
    return max(0, int((completed_at - started_at).total_seconds() * 1000))


def _stale_job_runs(
    db: Session,
    *,
    now: datetime,
    ttl_minutes: int,
) -> list[JobRun]:
    cutoff = now - timedelta(minutes=ttl_minutes)
    return db.scalars(
        select(JobRun)
        .where(JobRun.status.in_(STALE_JOB_STATUSES))
        .where(
            ((JobRun.started_at.is_not(None)) & (JobRun.started_at < cutoff))
            | ((JobRun.started_at.is_(None)) & (JobRun.enqueued_at < cutoff))
        )
        .order_by(JobRun.enqueued_at.asc(), JobRun.task_id.asc())
    ).all()


def count_stale_started_jobs(
    db: Session,
    *,
    now: datetime | None = None,
    ttl_minutes: int = 30,
) -> int:
    return len(_stale_job_runs(db, now=now or now_utc(), ttl_minutes=ttl_minutes))


def cleanup_stale_started_jobs(
    db: Session,
    *,
    now: datetime | None = None,
    ttl_minutes: int = 30,
) -> int:
    completed_at = now or now_utc()
    rows = _stale_job_runs(db, now=completed_at, ttl_minutes=ttl_minutes)
    for run in rows:
        previous_status = run.status
        started_at = run.started_at or run.enqueued_at
        run.status = "failed"
        run.completed_at = completed_at
        run.duration_ms = _duration_ms(started_at, completed_at)
        run.error_message = (
            f"Marked failed because job was stale after {ttl_minutes} minutes "
            f"in {previous_status} status."
        )
    if rows:
        db.flush()
    return len(rows)


def _ensure_job_run(
    db: Session,
    task_id: str,
    task_name: str,
    *,
    action_key: str | None = None,
    label: str | None = None,
    now: datetime | None = None,
) -> JobRun:
    run = db.get(JobRun, task_id)
    definition = definition_for_task(task_name)
    if run is not None:
        return run
    run = JobRun(
        task_id=task_id,
        task_name=task_name,
        action_key=action_key if action_key is not None else definition.action_key if definition else None,
        label=label if label is not None else definition.label if definition else task_name,
        status="queued",
        enqueued_at=now or now_utc(),
        args_json=[],
        kwargs_json={},
        result_json={},
        triggered_by="celery",
    )
    db.add(run)
    return run


def record_task_enqueued(
    task_id: str,
    task_name: str,
    *,
    args: list[Any] | tuple[Any, ...] | None = None,
    kwargs: dict[str, Any] | None = None,
    action_key: str | None = None,
    label: str | None = None,
    triggered_by: str = "celery",
    db: Session | None = None,
    now: datetime | None = None,
) -> JobRun:
    task_now = now or now_utc()
    definition = definition_for_task(task_name)
    row_values = {
        "task_id": task_id,
        "task_name": task_name,
        "action_key": action_key if action_key is not None else definition.action_key if definition else None,
        "label": label if label is not None else definition.label if definition else task_name,
        "status": "queued",
        "enqueued_at": task_now,
        "args_json": _json_value(list(args or [])),
        "kwargs_json": _json_dict(kwargs or {}),
        "result_json": {},
        "triggered_by": triggered_by,
    }

    def write(session: Session) -> JobRun:
        bind = session.get_bind()
        dialect_name = bind.dialect.name if bind is not None else ""
        insert_factory = {
            "postgresql": postgresql_insert,
            "sqlite": sqlite_insert,
        }.get(dialect_name)
        if insert_factory is None:
            run = _ensure_job_run(
                session,
                task_id,
                task_name,
                action_key=action_key,
                label=label,
                now=task_now,
            )
            run.enqueued_at = task_now
            run.args_json = row_values["args_json"]
            run.kwargs_json = row_values["kwargs_json"]
            run.triggered_by = triggered_by
            return run

        table = JobRun.__table__
        statement = insert_factory(table).values(**row_values)
        excluded = statement.excluded
        statement = statement.on_conflict_do_update(
            index_elements=[table.c.task_id],
            set_={
                "task_name": excluded.task_name,
                "action_key": excluded.action_key,
                "label": excluded.label,
                "status": case(
                    (table.c.status == "queued", excluded.status),
                    else_=table.c.status,
                ),
                "enqueued_at": excluded.enqueued_at,
                "args_json": excluded.args_json,
                "kwargs_json": excluded.kwargs_json,
                "triggered_by": excluded.triggered_by,
            },
        )
        session.execute(statement)
        run = session.get(JobRun, task_id)
        if run is None:
            session.flush()
            run = session.get(JobRun, task_id)
        if run is None:
            raise RuntimeError(f"Could not record job run for task {task_id}")
        session.refresh(run)
        return run

    return _with_session(db, write)


def record_task_started(
    task_id: str,
    task_name: str,
    *,
    args: list[Any] | tuple[Any, ...] | None = None,
    kwargs: dict[str, Any] | None = None,
    db: Session | None = None,
    now: datetime | None = None,
) -> JobRun:
    task_now = now or now_utc()
    definition = definition_for_task(task_name)
    row_values = {
        "task_id": task_id,
        "task_name": task_name,
        "action_key": definition.action_key if definition else None,
        "label": definition.label if definition else task_name,
        "status": "started",
        "enqueued_at": task_now,
        "started_at": task_now,
        "args_json": _json_value(list(args or [])),
        "kwargs_json": _json_dict(kwargs or {}),
        "result_json": {},
        "triggered_by": "celery",
    }

    def write(session: Session) -> JobRun:
        bind = session.get_bind()
        dialect_name = bind.dialect.name if bind is not None else ""
        insert_factory = {
            "postgresql": postgresql_insert,
            "sqlite": sqlite_insert,
        }.get(dialect_name)
        if insert_factory is None:
            run = _ensure_job_run(session, task_id, task_name, now=task_now)
            if run.status in {"queued", "started", "retry"}:
                run.status = "started"
            if run.started_at is None:
                run.started_at = task_now
            run.args_json = row_values["args_json"]
            run.kwargs_json = row_values["kwargs_json"]
            return run

        table = JobRun.__table__
        statement = insert_factory(table).values(**row_values)
        excluded = statement.excluded
        statement = statement.on_conflict_do_update(
            index_elements=[table.c.task_id],
            set_={
                "task_name": excluded.task_name,
                "action_key": func.coalesce(table.c.action_key, excluded.action_key),
                "label": table.c.label,
                "status": case(
                    (table.c.status.in_(["queued", "started", "retry"]), excluded.status),
                    else_=table.c.status,
                ),
                "started_at": func.coalesce(table.c.started_at, excluded.started_at),
                "args_json": excluded.args_json,
                "kwargs_json": excluded.kwargs_json,
                "triggered_by": table.c.triggered_by,
            },
        )
        session.execute(statement)
        run = session.get(JobRun, task_id)
        if run is None:
            session.flush()
            run = session.get(JobRun, task_id)
        if run is None:
            raise RuntimeError(f"Could not record job run for task {task_id}")
        session.refresh(run)
        return run

    return _with_session(db, write)


def record_task_success(
    task_id: str,
    task_name: str,
    result: Any,
    *,
    db: Session | None = None,
    now: datetime | None = None,
) -> JobRun:
    task_now = now or now_utc()

    def write(session: Session) -> JobRun:
        run = _ensure_job_run(session, task_id, task_name, now=task_now)
        run.status = "success"
        run.completed_at = task_now
        run.duration_ms = _duration_ms(run.started_at, task_now)
        run.result_json = _json_dict(result)
        run.error_message = None
        return run

    return _with_session(db, write)


def record_task_failure(
    task_id: str,
    task_name: str,
    exception: BaseException,
    *,
    traceback: str | None = None,
    db: Session | None = None,
    now: datetime | None = None,
) -> JobRun:
    task_now = now or now_utc()

    def write(session: Session) -> JobRun:
        run = _ensure_job_run(session, task_id, task_name, now=task_now)
        run.status = "failed"
        run.completed_at = task_now
        run.duration_ms = _duration_ms(run.started_at, task_now)
        run.error_message = str(exception)
        run.result_json = {"traceback": traceback} if traceback else {}
        return run

    return _with_session(db, write)


def _task_name(sender: Any = None, task: Any = None) -> str | None:
    for candidate in (sender, task):
        name = getattr(candidate, "name", None)
        if isinstance(name, str):
            return name
    return None


@signals.task_prerun.connect
def _on_task_prerun(
    sender: Any = None,
    task_id: str | None = None,
    task: Any = None,
    args: tuple[Any, ...] | None = None,
    kwargs: dict[str, Any] | None = None,
    **_: Any,
) -> None:
    task_name = _task_name(sender, task)
    if task_id is None or task_name not in JOB_DEFINITIONS:
        return
    record_task_started(task_id, task_name, args=args or [], kwargs=kwargs or {})


@signals.task_postrun.connect
def _on_task_postrun(
    sender: Any = None,
    task_id: str | None = None,
    task: Any = None,
    retval: Any = None,
    state: str | None = None,
    **_: Any,
) -> None:
    task_name = _task_name(sender, task)
    if task_id is None or task_name not in JOB_DEFINITIONS or state != "SUCCESS":
        return
    record_task_success(task_id, task_name, retval)


@signals.task_failure.connect
def _on_task_failure(
    sender: Any = None,
    task_id: str | None = None,
    exception: BaseException | None = None,
    traceback: Any = None,
    einfo: Any = None,
    **_: Any,
) -> None:
    task_name = _task_name(sender)
    if task_id is None or task_name not in JOB_DEFINITIONS or exception is None:
        return
    traceback_text = str(einfo or traceback) if einfo or traceback else None
    record_task_failure(task_id, task_name, exception, traceback=traceback_text)
