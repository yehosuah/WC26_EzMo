from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import CalibrationRun, Match, MatchPrediction, SourceSyncRun
from app.predictions.service import run_prediction_snapshots


def test_api_match_prediction_returns_latest_snapshot_with_components(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert match is not None

    response = client.get(f"/api/matches/{match.id}/prediction")

    assert response.status_code == 200
    payload = response.json()
    assert payload["match_id"] == match.id
    assert payload["prediction_run_id"]
    assert payload["model_version"] == "wdl_snapshot_v0"
    assert payload["feature_version"] == "stage5_chemistry_matchup_v0"
    assert payload["calibration_version"] == "uncalibrated_v0"
    assert payload["is_calibrated"] is False
    assert payload["p_home"] + payload["p_draw"] + payload["p_away"] == 1.0
    assert {component["component_name"] for component in payload["components"]} == {
        "elo",
        "poisson_score_model",
        "blend",
        "chemistry",
        "matchup",
    }
    assert payload["publication_readiness"] in {
        "publish_with_caveats",
        "screen_grade",
        "blocked",
    }
    assert any(
        warning["code"] in {"calibration_not_trained", "lineup_expected"}
        for warning in payload["warnings"]
    )
    assert payload["why_uncertain"]
    assert payload["what_would_change_this"]


def test_api_match_prediction_prefers_current_visible_snapshot(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
    )
    match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert match is not None
    older, newer = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id == match.id)
        .order_by(MatchPrediction.predicted_at.asc())
    ).all()
    older.status = "current"
    newer.status = "superseded"
    db_session.commit()

    response = client.get(f"/api/matches/{match.id}/prediction")

    assert response.status_code == 200
    payload = response.json()
    assert payload["id"] == older.id
    assert payload["status"] == "current"


def test_api_match_prediction_surfaces_calibration_and_source_readiness_blockers(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert match is not None
    db_session.add(
        CalibrationRun(
            id="prediction-readiness-newer-calibration",
            calibration_version="cal_20260610_130000",
            started_at=datetime(2026, 6, 10, 13, tzinfo=timezone.utc),
            completed_at=datetime(2026, 6, 10, 13, 5, tzinfo=timezone.utc),
            status="completed",
            window_size=500,
            min_samples=100,
            sample_count=500,
            warning=None,
            parameters_json={"biases": [0.02, -0.01, -0.01]},
        )
    )
    db_session.add(
        SourceSyncRun(
            id="prediction-readiness-fixture-sync-failed",
            source_key="fixture_sync",
            source_type="fixtures",
            status="failed",
            started_at=datetime(2026, 6, 10, 13, tzinfo=timezone.utc),
            completed_at=datetime(2026, 6, 10, 13, 1, tzinfo=timezone.utc),
            records_seen=0,
            records_created=0,
            records_updated=0,
            error_message="provider down",
            metadata_json={},
        )
    )
    db_session.commit()

    response = client.get(f"/api/matches/{match.id}/prediction")

    assert response.status_code == 200
    payload = response.json()
    warnings = {warning["code"]: warning for warning in payload["warnings"]}
    assert payload["publication_readiness"] == "blocked"
    assert warnings["calibration_mismatch"]["severity"] == "critical"
    assert "cal_20260610_130000" in warnings["calibration_mismatch"]["message"]
    assert warnings["source_health_degraded"]["severity"] == "critical"
    assert "fixture_sync=broken" in warnings["source_health_degraded"]["message"]
    assert any("calibration" in item.lower() for item in payload["why_uncertain"])
    assert any("source" in item.lower() for item in payload["why_uncertain"])
    assert any("rerun live predictions" in item.lower() for item in payload["what_would_change_this"])


def test_api_match_prediction_blocks_without_first_class_availability_feed(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert match is not None

    response = client.get(f"/api/matches/{match.id}/prediction")

    assert response.status_code == 200
    payload = response.json()
    warnings = {warning["code"]: warning for warning in payload["warnings"]}
    assert payload["publication_readiness"] == "blocked"
    assert warnings["official_availability_feed_missing"]["severity"] == "critical"
    assert "player_availability_snapshots" in warnings["official_availability_feed_missing"]["message"]
    assert any("availability" in item.lower() for item in payload["why_uncertain"])
    assert any("availability provider" in item.lower() for item in payload["what_would_change_this"])


def test_api_match_prediction_history_explains_probability_movement(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert match is not None
    first_prediction = db_session.scalars(
        select(MatchPrediction).where(MatchPrediction.match_id == match.id)
    ).first()
    assert first_prediction is not None
    first_prediction.status = "locked"
    first_prediction.p_home = 0.34
    first_prediction.p_draw = 0.31
    first_prediction.p_away = 0.35
    first_prediction.raw_p_home = 0.34
    first_prediction.raw_p_draw = 0.31
    first_prediction.raw_p_away = 0.35
    first_prediction.predicted_class = "A"
    for component in first_prediction.components:
        if component.component_name == "elo":
            component.p_home = 0.32
            component.p_draw = 0.32
            component.p_away = 0.36
        if component.component_name == "poisson_score_model":
            component.p_home = 0.36
            component.p_draw = 0.30
            component.p_away = 0.34
    db_session.commit()

    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
    )

    response = client.get(f"/api/matches/{match.id}/prediction-history")

    assert response.status_code == 200
    payload = response.json()
    assert payload["match_id"] == match.id
    assert len(payload["snapshots"]) == 2
    assert payload["movement"]["previous_prediction_id"] == first_prediction.id
    assert payload["movement"]["current_prediction_id"] != first_prediction.id
    assert payload["movement"]["largest_delta_class"] in {"H", "D", "A"}
    assert payload["movement"]["changed_predicted_class"] is True
    assert payload["movement"]["review_label"] == "Prediction moved"
    assert payload["movement"]["drivers"]
