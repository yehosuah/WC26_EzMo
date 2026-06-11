from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import CalibrationRun, LineupFeatureSnapshot, Match, MatchPrediction
from app.predictions.service import run_prediction_snapshots


def score_demo_predictions(db_session: Session) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    predictions = db_session.scalars(select(MatchPrediction)).all()
    for index, prediction in enumerate(predictions):
        match = db_session.get(Match, prediction.match_id)
        assert match is not None
        match.status = "final"
        match.home_score_ft = 2 if index == 0 else 0
        match.away_score_ft = 0 if index == 0 else 1
        match.target_wdl = "H" if index == 0 else "A"
    db_session.commit()
    score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )


def test_model_performance_endpoint_returns_active_vs_baseline_comparison(
    client: TestClient,
    db_session: Session,
) -> None:
    score_demo_predictions(db_session)

    response = client.get("/api/model/performance")

    assert response.status_code == 200
    payload = response.json()
    model_keys = {row["model_key"] for row in payload["model_comparison"]}
    assert model_keys == {"active_model", "elo_only", "poisson_only"}
    assert payload["summary"]["scored_predictions"] == 3
    assert payload["rolling_metrics"]
    assert {"log_loss", "brier_score", "ranked_probability_score"}.issubset(
        payload["model_comparison"][0]["metrics"].keys()
    )
    assert payload["best_calls"]
    assert payload["worst_calls"]


def test_model_calibration_endpoint_separates_home_draw_away_and_confidence_buckets(
    client: TestClient,
    db_session: Session,
) -> None:
    score_demo_predictions(db_session)

    response = client.get("/api/model/calibration")

    assert response.status_code == 200
    payload = response.json()
    classes = {bucket["outcome_class"] for bucket in payload["classwise_buckets"]}
    assert classes == {"H", "D", "A"}
    assert isinstance(payload["draw_calibration_error"], float)
    assert [bucket["label"] for bucket in payload["confidence_buckets"]] == [
        "low",
        "medium",
        "high",
    ]
    assert payload["warnings"]


def test_model_summary_endpoint_focuses_world_cup_current_prediction_slate(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    db_session.add(
        CalibrationRun(
            id="cal_run_after_latest_predictions",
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
    first_prediction = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.desc(), MatchPrediction.id)
    ).first()
    assert first_prediction is not None
    stale_snapshot = db_session.scalars(
        select(LineupFeatureSnapshot).where(
            LineupFeatureSnapshot.match_prediction_id == first_prediction.id
        )
    ).first()
    assert stale_snapshot is not None
    db_session.delete(stale_snapshot)
    db_session.commit()

    response = client.get("/api/model/summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["tournament"]["id"] == "comp_demo_wc26"
    assert payload["latest_run"]["run_id"].startswith("run_stage5")
    assert payload["prediction_coverage"]["total_scheduled"] == 3
    assert payload["prediction_coverage"]["predicted_scheduled"] == 3
    assert payload["prediction_coverage"]["coverage_rate"] == 1
    assert payload["calibration_mismatch"]["is_mismatch"] is True
    assert payload["calibration_mismatch"]["latest_trained_calibration"] == "cal_20260610_130000"
    assert payload["disagreements"]
    first_disagreement = payload["disagreements"][0]
    assert first_disagreement["review_label"] == "Review candidate"
    assert first_disagreement["review_reason"].startswith("Final model differs from")
    assert first_disagreement["largest_delta_class"] in {"H", "D", "A"}
    assert first_disagreement["model_top_class"] in {"H", "D", "A"}
    assert first_disagreement["baseline_top_class"] in {"H", "D", "A"}
    assert payload["stale_inputs"]
    assert any(item["code"] == "lineup_snapshot_missing" for item in payload["stale_inputs"])


def test_model_disagreements_endpoint_frames_gaps_as_review_candidates(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    response = client.get("/api/model/disagreements")

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"]
    row = payload["items"][0]
    assert row["disagreement_type"] == "model_vs_baseline"
    assert row["review_label"] == "Review candidate"
    assert row["review_reason"].startswith("Final model differs from")
    assert row["largest_delta_class"] in {"H", "D", "A"}
    assert row["model_top_class"] in {"H", "D", "A"}
    assert row["baseline_top_class"] in {"H", "D", "A"}
