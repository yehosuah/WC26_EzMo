from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.jobs.score_predictions import score_completed_predictions
from app.models import Match, MatchPrediction
from app.predictions.service import run_prediction_snapshots


def test_reports_endpoint_returns_best_worst_calls_and_warnings(
    client: TestClient,
    db_session: Session,
) -> None:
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
        match.home_score_ft = 1 if index != 1 else 0
        match.away_score_ft = 0 if index != 1 else 2
        match.target_wdl = "H" if index != 1 else "A"
    db_session.commit()
    score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )

    response = client.get("/api/reports")

    assert response.status_code == 200
    payload = response.json()
    assert payload["headline"] == "Stage 3 model quality report"
    assert payload["kpis"]
    assert payload["best_calls"]
    assert payload["worst_calls"]
    assert payload["warnings"]
    assert {row["model_key"] for row in payload["model_comparison"]} == {
        "active_model",
        "elo_only",
        "poisson_only",
    }
