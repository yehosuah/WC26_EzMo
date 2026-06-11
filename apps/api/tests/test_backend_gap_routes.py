from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import Match, MatchPrediction, Team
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
