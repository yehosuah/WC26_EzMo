from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import CalibrationRun, LineupFeatureSnapshot, Match, MatchPrediction, ModelMetric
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


def test_model_performance_warns_when_active_underperforms_latest_elo_baseline(
    client: TestClient,
    db_session: Session,
) -> None:
    _add_metric_triplet(
        db_session,
        model_key="active_model",
        model_version="advanced_v1",
        log_loss=0.40,
        brier_score=0.20,
        ranked_probability_score=0.15,
        computed_at=datetime(2026, 6, 1, 12, tzinfo=timezone.utc),
    )
    _add_metric_triplet(
        db_session,
        model_key="active_model",
        model_version="advanced_v2",
        log_loss=0.80,
        brier_score=0.35,
        ranked_probability_score=0.27,
        computed_at=datetime(2026, 6, 15, 12, tzinfo=timezone.utc),
    )
    _add_metric_triplet(
        db_session,
        model_key="elo_only",
        model_version="elo_baseline_v1",
        log_loss=0.55,
        brier_score=0.25,
        ranked_probability_score=0.20,
        computed_at=datetime(2026, 6, 15, 12, tzinfo=timezone.utc),
    )
    db_session.commit()

    response = client.get("/api/model/performance")

    assert response.status_code == 200
    payload = response.json()
    assert payload["summary"]["best_model_key"] == "elo_only"
    warning = next(
        item for item in payload["warnings"] if item["code"] == "active_underperforms_baseline"
    )
    assert warning["severity"] == "warning"
    assert warning["metric_name"] == "log_loss"
    assert warning["metric_value"] == 0.80
    assert "underperforms Elo baseline" in warning["message"]
    assert "should not be treated as healthy" in warning["message"]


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
    predictions = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.match_id.asc())
    ).all()
    assert len(predictions) == 3
    _set_prediction_probabilities(
        predictions[0],
        p_home=0.70,
        p_draw=0.20,
        p_away=0.10,
        predicted_class="H",
        confidence="high",
    )
    _set_prediction_probabilities(
        predictions[1],
        p_home=0.50,
        p_draw=0.30,
        p_away=0.20,
        predicted_class="H",
        confidence="medium",
    )
    _set_prediction_probabilities(
        predictions[2],
        p_home=0.40,
        p_draw=0.35,
        p_away=0.25,
        predicted_class="H",
        confidence="low",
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
    assert payload["calibration_mismatch"]["severity"] == "critical"
    distribution = payload["prediction_distribution"]
    assert distribution["scheduled_prediction_count"] == 3
    assert distribution["average_top_probability"] == 0.533333
    assert distribution["confidence_counts"] == {"low": 1, "medium": 1, "high": 1}
    assert distribution["duplicate_current_prediction_count"] == 0
    mismatch_warning = next(
        item for item in payload["warnings"] if item["code"] == "calibration_mismatch"
    )
    assert mismatch_warning["severity"] == "critical"
    assert payload["disagreements"]
    first_disagreement = payload["disagreements"][0]
    assert first_disagreement["review_label"] == "Review candidate"
    assert first_disagreement["review_reason"].startswith("Final model differs from")
    assert first_disagreement["largest_delta_class"] in {"H", "D", "A"}
    assert first_disagreement["model_top_class"] in {"H", "D", "A"}
    assert first_disagreement["baseline_top_class"] in {"H", "D", "A"}
    assert payload["stale_inputs"]
    assert any(item["code"] == "lineup_snapshot_missing" for item in payload["stale_inputs"])


def test_model_summary_blocks_calibration_when_no_trained_calibration_exists(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    response = client.get("/api/model/summary")

    assert response.status_code == 200
    payload = response.json()
    mismatch = payload["calibration_mismatch"]
    assert mismatch["is_mismatch"] is True
    assert mismatch["latest_run_calibration"] == "uncalibrated_v0"
    assert mismatch["latest_trained_calibration"] is None
    assert mismatch["severity"] == "critical"
    assert "No trained calibration" in mismatch["message"]


def test_model_summary_distribution_prefers_current_snapshots_and_counts_duplicates(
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
    matches = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).all()
    assert len(matches) == 3

    first_older, first_newer = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id == matches[0].id)
        .order_by(MatchPrediction.predicted_at.asc())
    ).all()
    first_older.status = "current"
    first_newer.status = "superseded"
    _set_prediction_probabilities(
        first_older,
        p_home=0.70,
        p_draw=0.20,
        p_away=0.10,
        predicted_class="H",
        confidence="high",
    )
    _set_prediction_probabilities(
        first_newer,
        p_home=0.90,
        p_draw=0.05,
        p_away=0.05,
        predicted_class="H",
        confidence="high",
    )

    second_older, second_newer = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id == matches[1].id)
        .order_by(MatchPrediction.predicted_at.asc())
    ).all()
    second_older.status = "current"
    second_newer.status = "current"
    _set_prediction_probabilities(
        second_older,
        p_home=0.65,
        p_draw=0.20,
        p_away=0.15,
        predicted_class="H",
        confidence="high",
    )
    _set_prediction_probabilities(
        second_newer,
        p_home=0.50,
        p_draw=0.30,
        p_away=0.20,
        predicted_class="H",
        confidence="medium",
    )

    third_older, third_newer = db_session.scalars(
        select(MatchPrediction)
        .where(MatchPrediction.match_id == matches[2].id)
        .order_by(MatchPrediction.predicted_at.asc())
    ).all()
    third_older.status = "superseded"
    third_newer.status = "current"
    _set_prediction_probabilities(
        third_older,
        p_home=0.80,
        p_draw=0.10,
        p_away=0.10,
        predicted_class="H",
        confidence="high",
    )
    _set_prediction_probabilities(
        third_newer,
        p_home=0.40,
        p_draw=0.35,
        p_away=0.25,
        predicted_class="H",
        confidence="low",
    )
    db_session.commit()

    response = client.get("/api/model/summary")

    assert response.status_code == 200
    payload = response.json()
    distribution = payload["prediction_distribution"]
    assert distribution["scheduled_prediction_count"] == 3
    assert distribution["average_top_probability"] == 0.533333
    assert distribution["confidence_counts"] == {"low": 1, "medium": 1, "high": 1}
    assert distribution["duplicate_current_prediction_count"] == 1
    assert any(
        item["match_id"] == matches[0].id and item["code"] == "prediction_run_stale"
        for item in payload["stale_inputs"]
    )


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


def _add_metric_triplet(
    db_session: Session,
    *,
    model_key: str,
    model_version: str,
    log_loss: float,
    brier_score: float,
    ranked_probability_score: float,
    computed_at: datetime,
) -> None:
    window_start = computed_at.replace(day=1)
    for metric_name, value in {
        "log_loss": log_loss,
        "brier_score": brier_score,
        "ranked_probability_score": ranked_probability_score,
    }.items():
        db_session.add(
            ModelMetric(
                id=f"metric_{model_key}_{model_version}_{metric_name}",
                model_key=model_key,
                model_version=model_version,
                calibration_version=model_version,
                metric_name=metric_name,
                metric_value=value,
                sample_count=100,
                window_start=window_start,
                window_end=computed_at,
                computed_at=computed_at,
                dimensions_json={"source": "test"},
            )
        )


def _set_prediction_probabilities(
    prediction: MatchPrediction,
    *,
    p_home: float,
    p_draw: float,
    p_away: float,
    predicted_class: str,
    confidence: str,
) -> None:
    prediction.raw_p_home = p_home
    prediction.raw_p_draw = p_draw
    prediction.raw_p_away = p_away
    prediction.p_home = p_home
    prediction.p_draw = p_draw
    prediction.p_away = p_away
    prediction.predicted_class = predicted_class
    prediction.confidence = confidence
