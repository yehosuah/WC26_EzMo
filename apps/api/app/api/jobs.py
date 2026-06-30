from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from celery.exceptions import CeleryError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.celery_app import celery_app
from app.db import get_db
from app.jobs.history import RERUN_ACTIONS, cleanup_stale_started_jobs, record_task_enqueued
from app.models import JobRun
from app.schemas import JobRerunAction, JobRerunResponse, JobRunRow, JobSummary, JobsResponse

router = APIRouter(tags=["jobs"])

TRUE_VALUES = {"1", "true", "yes", "on", "local"}
RUNNING_STATUSES = {"queued", "started", "retry"}


def local_reruns_enabled(request: Request) -> bool:
    enabled = os.getenv("WC26_ENABLE_LOCAL_JOB_RERUNS", "").lower() in TRUE_VALUES
    if not enabled:
        return False
    host = request.headers.get("host", "").split(":", maxsplit=1)[0].strip("[]").lower()
    return host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def job_row(run: JobRun) -> JobRunRow:
    return JobRunRow(
        task_id=run.task_id,
        task_name=run.task_name,
        action_key=run.action_key,
        label=run.label,
        status=run.status,
        enqueued_at=run.enqueued_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        duration_ms=run.duration_ms,
        args=run.args_json,
        kwargs=run.kwargs_json,
        result=run.result_json,
        error_message=run.error_message,
        triggered_by=run.triggered_by,
    )


def job_summary(db: Session, generated_at: datetime) -> JobSummary:
    failed_since = generated_at - timedelta(hours=24)
    return JobSummary(
        total_tracked=db.scalar(select(func.count()).select_from(JobRun)) or 0,
        running=db.scalar(
            select(func.count())
            .select_from(JobRun)
            .where(JobRun.status.in_(RUNNING_STATUSES))
        )
        or 0,
        failed_last_24h=db.scalar(
            select(func.count())
            .select_from(JobRun)
            .where(JobRun.status == "failed", JobRun.completed_at >= failed_since)
        )
        or 0,
        last_success_at=db.scalar(
            select(func.max(JobRun.completed_at)).where(JobRun.status == "success")
        ),
    )


def rerun_actions(enabled: bool) -> list[JobRerunAction]:
    return [
        JobRerunAction(
            action_key=definition.action_key or action_key,
            label=definition.label,
            task_name=definition.task_name,
            description=definition.description,
            enabled=enabled,
            local_only=True,
        )
        for action_key, definition in RERUN_ACTIONS.items()
    ]


@router.get("/jobs", response_model=JobsResponse)
def get_jobs(
    request: Request,
    limit: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
) -> JobsResponse:
    generated_at = datetime.now(timezone.utc)
    cleaned = cleanup_stale_started_jobs(db, now=generated_at)
    if cleaned:
        db.commit()
    rows = db.scalars(select(JobRun).order_by(JobRun.enqueued_at.desc()).limit(limit)).all()
    actions_enabled = local_reruns_enabled(request)
    return JobsResponse(
        generated_at=generated_at,
        summary=job_summary(db, generated_at),
        rerun_actions=rerun_actions(actions_enabled),
        recent_jobs=[job_row(run) for run in rows],
    )


@router.post(
    "/jobs/actions/{action_key}/run",
    response_model=JobRerunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def rerun_job_action(
    action_key: str,
    request: Request,
    db: Session = Depends(get_db),
) -> JobRerunResponse:
    definition = RERUN_ACTIONS.get(action_key)
    if definition is None:
        raise HTTPException(status_code=404, detail="Job action is not available")
    if not local_reruns_enabled(request):
        raise HTTPException(
            status_code=403,
            detail="Local job reruns are only available from localhost when enabled for Docker.",
        )

    try:
        async_result = celery_app.send_task(
            definition.task_name,
            args=list(definition.args),
            kwargs=dict(definition.kwargs),
        )
    except CeleryError as exc:
        raise HTTPException(status_code=503, detail=f"Could not queue job: {exc}") from exc

    enqueued_at = datetime.now(timezone.utc)
    record_task_enqueued(
        async_result.id,
        definition.task_name,
        args=definition.args,
        kwargs=definition.kwargs,
        action_key=definition.action_key,
        label=definition.label,
        triggered_by="local_api",
        db=db,
        now=enqueued_at,
    )
    db.commit()
    return JobRerunResponse(
        action_key=definition.action_key or action_key,
        task_name=definition.task_name,
        task_id=async_result.id,
        status="queued",
        enqueued_at=enqueued_at,
    )
