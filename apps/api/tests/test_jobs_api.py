from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import JobRun


LOCAL_HEADERS = {"host": "localhost:8000"}


def test_jobs_endpoint_returns_recent_task_history_and_local_rerun_actions(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_ENABLE_LOCAL_JOB_RERUNS", "true")
    now = datetime.now(timezone.utc)
    db_session.add_all(
        [
            JobRun(
                task_id="task_sync_failed",
                task_name="wc26.sync_results",
                action_key="sync-results",
                label="Sync results",
                status="failed",
                enqueued_at=now - timedelta(minutes=8),
                started_at=now - timedelta(minutes=7),
                completed_at=now - timedelta(minutes=6),
                duration_ms=60_000,
                args_json=[],
                kwargs_json={},
                result_json={},
                error_message="source timeout",
                triggered_by="celery-beat",
            ),
            JobRun(
                task_id="task_predict_success",
                task_name="wc26.run_predictions",
                action_key="run-predictions",
                label="Run predictions",
                status="success",
                enqueued_at=now - timedelta(minutes=3),
                started_at=now - timedelta(minutes=3, seconds=-1),
                completed_at=now - timedelta(minutes=2),
                duration_ms=3_000,
                args_json=[],
                kwargs_json={},
                result_json={"matches_predicted": 104},
                error_message=None,
                triggered_by="local_api",
            ),
        ]
    )
    db_session.commit()

    response = client.get("/api/jobs?limit=5", headers=LOCAL_HEADERS)

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["total_tracked"] == 2
    assert payload["summary"]["running"] == 0
    assert payload["summary"]["failed_last_24h"] == 1
    assert payload["recent_jobs"][0]["task_id"] == "task_predict_success"
    assert payload["recent_jobs"][0]["status"] == "success"
    assert payload["recent_jobs"][0]["result"]["matches_predicted"] == 104
    assert payload["recent_jobs"][1]["error_message"] == "source timeout"
    actions = {action["action_key"]: action for action in payload["rerun_actions"]}
    assert actions["refresh-worldcup-results"]["task_name"] == "wc26.refresh_worldcup_results"
    assert actions["refresh-all-sources"]["task_name"] == "wc26.refresh_all_sources"
    assert actions["sync-results"]["enabled"] is True
    assert actions["run-predictions"]["task_name"] == "wc26.run_predictions"
    assert actions["recalibrate"]["local_only"] is True
    assert actions["evaluate-feature-blender"]["task_name"] == "wc26.evaluate_feature_blender"
    assert actions["train-evaluate-promote-model"]["task_name"] == "wc26.train_evaluate_promote_model"


def test_jobs_rerun_endpoint_dispatches_only_whitelisted_local_actions(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_ENABLE_LOCAL_JOB_RERUNS", "true")
    from app.api import jobs as jobs_api

    sent: list[tuple[str, list[object] | None, dict[str, object] | None]] = []

    def fake_send_task(
        task_name: str,
        args: list[object] | None = None,
        kwargs: dict[str, object] | None = None,
    ) -> SimpleNamespace:
        sent.append((task_name, args, kwargs))
        return SimpleNamespace(id="celery_task_123")

    monkeypatch.setattr(jobs_api.celery_app, "send_task", fake_send_task)

    response = client.post("/api/jobs/actions/run-predictions/run", headers=LOCAL_HEADERS)

    assert response.status_code == 202
    assert response.json()["task_id"] == "celery_task_123"
    assert sent == [("wc26.run_predictions", [], {})]
    stored = db_session.get(JobRun, "celery_task_123")
    assert stored is not None
    assert stored.task_name == "wc26.run_predictions"
    assert stored.action_key == "run-predictions"
    assert stored.status == "queued"
    assert stored.triggered_by == "local_api"


def test_jobs_rerun_endpoint_tolerates_worker_recording_task_first(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_ENABLE_LOCAL_JOB_RERUNS", "true")
    from app.api import jobs as jobs_api
    from app.jobs.history import record_task_started

    def fake_send_task(
        task_name: str,
        args: list[object] | None = None,
        kwargs: dict[str, object] | None = None,
    ) -> SimpleNamespace:
        record_task_started(
            "celery_task_raced",
            task_name,
            args=args or [],
            kwargs=kwargs or {},
            db=db_session,
        )
        return SimpleNamespace(id="celery_task_raced")

    monkeypatch.setattr(jobs_api.celery_app, "send_task", fake_send_task)

    response = client.post("/api/jobs/actions/run-predictions/run", headers=LOCAL_HEADERS)

    assert response.status_code == 202
    assert response.json()["task_id"] == "celery_task_raced"
    stored = db_session.get(JobRun, "celery_task_raced")
    assert stored is not None
    assert stored.status == "started"
    assert stored.action_key == "run-predictions"
    assert stored.triggered_by == "local_api"


def test_jobs_rerun_endpoint_rejects_non_local_hosts(
    client: TestClient,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_ENABLE_LOCAL_JOB_RERUNS", "true")

    response = client.post(
        "/api/jobs/actions/run-predictions/run",
        headers={"host": "wc26.example.com"},
    )

    assert response.status_code == 403
