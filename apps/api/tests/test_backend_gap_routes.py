from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import CalibrationRun, JobRun, Match, MatchPrediction, ModelAlert, SourceSyncRun, Team
from app.predictions.service import run_prediction_snapshots


PREDICTED_AT = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def seed_predictions(db_session: Session) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)


def first_predicted_match(db_session: Session) -> Match:
    match = db_session.scalars(
        select(Match)
        .join(MatchPrediction, Match.id == MatchPrediction.match_id)
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None
    return match


def test_data_health_endpoint_summarizes_backend_operational_gaps(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    response = client.get("/api/data-health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["health_status"] in {"healthy", "warning", "stale", "broken"}
    assert payload["summary"]["fixtures_total"] == 6
    assert payload["summary"]["scheduled_matches"] == 3
    assert payload["summary"]["missing_predictions"] == 3
    assert {"fixture_sync", "result_sync", "lineup_sync", "player_value_sync", "elo_sync"} <= {
        row["source_key"] for row in payload["source_statuses"]
    }
    assert {"prediction_jobs", "calibration_jobs"} <= {
        row["job_key"] for row in payload["job_statuses"]
    }
    assert any(check["code"] == "missing_predictions" for check in payload["checks"])


def test_source_health_endpoint_reports_sources_without_persisting_alerts(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    attempted_at = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
    db_session.add(
        SourceSyncRun(
            id="fixture-sync-failed",
            source_key="fixture_sync",
            source_type="fixtures",
            status="failed",
            started_at=attempted_at,
            completed_at=attempted_at,
            records_seen=0,
            records_created=0,
            records_updated=0,
            error_message="provider down",
            metadata_json={},
        )
    )
    db_session.flush()

    response = client.get("/api/sources/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["health_status"] in {"healthy", "warning", "stale", "broken"}
    assert payload["summary"]["broken"] >= 1
    fixture_status = next(
        row for row in payload["sources"] if row["source_key"] == "fixture_sync"
    )
    assert fixture_status["status"] == "broken"
    assert fixture_status["last_attempt_at"] is not None
    assert fixture_status["last_failure_at"] is not None
    assert "provider down" in fixture_status["message"]
    assert db_session.scalar(select(func.count()).select_from(ModelAlert)) == 0


def test_jobs_endpoint_cleans_stale_runs_before_summary(
    client: TestClient,
    db_session: Session,
) -> None:
    now = datetime.now(timezone.utc)
    stale_started_at = now - timedelta(minutes=45)
    db_session.add(
        JobRun(
            task_id="stale-api-job",
            task_name="wc26.run_predictions",
            action_key="run-predictions",
            label="Run predictions",
            status="started",
            enqueued_at=stale_started_at,
            started_at=stale_started_at,
            args_json=[],
            kwargs_json={},
            result_json={},
            triggered_by="celery",
        )
    )
    db_session.flush()

    response = client.get("/api/jobs")

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["running"] == 0
    stale_row = next(row for row in payload["recent_jobs"] if row["task_id"] == "stale-api-job")
    assert stale_row["status"] == "failed"
    assert stale_row["completed_at"] is not None
    assert "stale" in stale_row["error_message"].lower()


def test_ops_readiness_blocks_unhealthy_publication_state(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_predictions(db_session)
    now = datetime(2026, 6, 10, 13, tzinfo=timezone.utc)
    prediction = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.status == "current")
        .order_by(MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    db_session.add(
        MatchPrediction(
            id=f"{prediction.id}-duplicate",
            match_id=prediction.match_id,
            prediction_run_id=prediction.prediction_run_id,
            model_version=prediction.model_version,
            feature_version=prediction.feature_version,
            calibration_version=prediction.calibration_version,
            predicted_at=prediction.predicted_at + timedelta(minutes=1),
            prediction_type=prediction.prediction_type,
            raw_p_home=prediction.raw_p_home,
            raw_p_draw=prediction.raw_p_draw,
            raw_p_away=prediction.raw_p_away,
            p_home=prediction.p_home,
            p_draw=prediction.p_draw,
            p_away=prediction.p_away,
            predicted_class=prediction.predicted_class,
            confidence=prediction.confidence,
            entropy=prediction.entropy,
            is_calibrated=prediction.is_calibrated,
            status="current",
        )
    )
    db_session.add(
        CalibrationRun(
            id="calibration-latest",
            calibration_version="cal_20260610_130000",
            started_at=now,
            completed_at=now,
            status="completed",
            window_size=100,
            min_samples=20,
            sample_count=100,
            warning=None,
            parameters_json={},
        )
    )
    stale_started_at = now - timedelta(minutes=45)
    db_session.add(
        JobRun(
            task_id="readiness-stale-job",
            task_name="wc26.run_predictions",
            action_key="run-predictions",
            label="Run predictions",
            status="started",
            enqueued_at=stale_started_at,
            started_at=stale_started_at,
            args_json=[],
            kwargs_json={},
            result_json={},
            triggered_by="celery",
        )
    )
    db_session.add(
        SourceSyncRun(
            id="readiness-fixture-sync-failed",
            source_key="fixture_sync",
            source_type="fixtures",
            status="failed",
            started_at=now,
            completed_at=now,
            records_seen=0,
            records_created=0,
            records_updated=0,
            error_message="provider down",
            metadata_json={},
        )
    )
    db_session.flush()

    response = client.get("/api/ops/readiness")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "blocked"
    checks = {check["code"]: check for check in payload["checks"]}
    assert checks["duplicate_current_predictions"]["status"] == "passed"
    assert checks["duplicate_current_predictions"]["count"] == 0
    assert checks["duplicate_current_predictions"]["cleaned_count"] == 1
    assert checks["stale_started_jobs"]["status"] == "blocked"
    assert checks["calibration_mismatch"]["status"] == "blocked"
    assert checks["source_health"]["status"] == "blocked"
    assert payload["summary"]["duplicate_current_predictions"] == 0
    assert payload["summary"]["duplicate_current_predictions_cleaned"] == 1
    assert payload["summary"]["stale_started_jobs"] == 1
    assert payload["summary"]["source_health_problems"] >= 1
    assert payload["summary"]["calibration_mismatch"] is True
    assert db_session.get(MatchPrediction, f"{prediction.id}-duplicate").status == "current"
    assert db_session.get(MatchPrediction, prediction.id).status == "superseded"


def test_model_run_and_diagnostic_endpoints_use_stored_snapshots(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_predictions(db_session)

    runs_response = client.get("/api/model/runs")

    assert runs_response.status_code == 200
    runs_payload = runs_response.json()
    assert runs_payload["runs"]
    run = runs_payload["runs"][0]
    assert run["model_version"] == "wdl_snapshot_v0"
    assert run["feature_version"] == "stage5_chemistry_matchup_v0"
    assert run["predictions_count"] == 3

    detail_response = client.get(f"/api/model/runs/{run['run_id']}")
    drift_response = client.get("/api/model/drift")
    importance_response = client.get("/api/model/feature-importance")
    disagreements_response = client.get("/api/model/disagreements")

    assert detail_response.status_code == 200
    assert detail_response.json()["run"]["run_id"] == run["run_id"]
    assert detail_response.json()["predictions"]
    assert drift_response.status_code == 200
    assert set(drift_response.json()) >= {"generated_at", "metrics", "warnings"}
    assert importance_response.status_code == 200
    assert {row["feature_name"] for row in importance_response.json()["features"]} >= {
        "elo",
        "poisson_score_model",
        "lineup",
        "chemistry",
        "matchup",
    }
    assert disagreements_response.status_code == 200
    assert disagreements_response.json()["items"]


def test_team_routes_return_backend_view_models(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_predictions(db_session)
    team = db_session.scalars(select(Team).order_by(Team.id.asc())).first()
    assert team is not None

    list_response = client.get("/api/teams")
    detail_response = client.get(f"/api/teams/{team.id}")
    summary_response = client.get(f"/api/teams/{team.id}/summary")
    ratings_response = client.get(f"/api/teams/{team.id}/ratings")
    matches_response = client.get(f"/api/teams/{team.id}/matches")
    model_results_response = client.get(f"/api/teams/{team.id}/model-results")

    assert list_response.status_code == 200
    assert list_response.json()["teams"]
    assert detail_response.status_code == 200
    assert detail_response.json()["team"]["id"] == team.id
    assert summary_response.status_code == 200
    assert set(summary_response.json()) >= {"team", "ratings", "lineup", "chemistry", "model_results"}
    assert ratings_response.status_code == 200
    assert ratings_response.json()["ratings"]
    assert matches_response.status_code == 200
    assert matches_response.json()["matches"]
    assert model_results_response.status_code == 200
    assert set(model_results_response.json()) >= {"team", "matches_predicted", "log_loss", "warnings"}


def test_match_feature_lineup_and_postmortem_subresources(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_predictions(db_session)
    match = first_predicted_match(db_session)

    features_response = client.get(f"/api/matches/{match.id}/features")
    lineups_response = client.get(f"/api/matches/{match.id}/lineups")

    assert features_response.status_code == 200
    features_payload = features_response.json()
    assert features_payload["match_id"] == match.id
    assert set(features_payload["feature_versions"]) >= {
        "feature_version",
        "chemistry_feature_version",
        "matchup_feature_version",
    }
    assert "lineup_features" in features_payload
    assert "matchup_features" in features_payload
    assert lineups_response.status_code == 200
    assert lineups_response.json()["status"] in {"expected", "confirmed", "unavailable"}

    match.status = "final"
    match.target_wdl = "H"
    match.home_score_ft = 2
    match.away_score_ft = 0
    db_session.commit()
    score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    postmortem_response = client.get(f"/api/matches/{match.id}/postmortem")

    assert postmortem_response.status_code == 200
    payload = postmortem_response.json()
    assert payload["match_id"] == match.id
    assert payload["result_wdl"] == "H"
    assert payload["prediction"]["log_loss"] is not None
    assert payload["rating_update"]["status"] in {"unavailable", "available"}
