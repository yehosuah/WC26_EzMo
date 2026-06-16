from datetime import datetime, timezone
from random import Random

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.api.tournaments import simulated_scoreline
from app.jobs.score_predictions import score_completed_predictions
from app.models import Match, MatchPrediction, PredictionRun
from app.predictions.service import run_prediction_snapshots


PREDICTED_AT = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def seed_tournament_predictions(db_session: Session) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)


def seed_scored_tournament_predictions(db_session: Session) -> None:
    seed_tournament_predictions(db_session)
    predicted_matches = db_session.scalars(
        select(Match)
        .join(MatchPrediction, Match.id == MatchPrediction.match_id)
        .order_by(Match.kickoff_at.asc())
    ).all()
    results = [("H", 2, 0), ("D", 1, 1), ("A", 0, 2)]
    for match, (target, home_score, away_score) in zip(predicted_matches, results):
        match.status = "final"
        match.target_wdl = target
        match.home_score_ft = home_score
        match.away_score_ft = away_score
    db_session.commit()
    score_completed_predictions(
        db_session,
        computed_at=datetime(2026, 6, 23, 12, tzinfo=timezone.utc),
    )


def test_tournament_list_and_detail_return_health_summaries(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_tournament_predictions(db_session)

    list_response = client.get("/api/tournaments")
    detail_response = client.get("/api/tournaments/comp_demo_wc26")

    assert list_response.status_code == 200
    assert detail_response.status_code == 200
    tournament = list_response.json()["tournaments"][0]
    assert tournament["competition"]["slug"] == "demo_wc26"
    assert tournament["matches_total"] == 6
    assert tournament["upcoming_matches"] == 3
    assert tournament["completed_matches"] == 3
    assert tournament["matches_predicted"] == 3
    assert detail_response.json()["summary"]["competition"]["id"] == "comp_demo_wc26"


def test_tournament_stage_matches_and_standings_include_context(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_tournament_predictions(db_session)

    stage_response = client.get("/api/tournaments/comp_demo_wc26/stage")
    matches_response = client.get("/api/tournaments/comp_demo_wc26/matches")
    standings_response = client.get("/api/tournaments/comp_demo_wc26/standings")

    assert stage_response.status_code == 200
    assert matches_response.status_code == 200
    assert standings_response.status_code == 200
    stage = stage_response.json()
    matches = matches_response.json()["matches"]
    standings = standings_response.json()["standings"]
    assert stage["current_stage"] == "Group Stage"
    assert stage["stage_type"] == "group"
    assert any(warning["code"] == "neutral_site_context" for warning in stage["pressure_context"])
    predicted = [match for match in matches if match["prediction"] is not None]
    assert len(predicted) == 3
    assert all(
        {"p_home", "p_draw", "p_away"} <= set(match["prediction"]["probabilities"])
        for match in predicted
    )
    assert standings[0]["points"] >= standings[-1]["points"]


def test_tournament_model_summary_preserves_snapshot_versions(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_tournament_predictions(db_session)

    response = client.get("/api/tournaments/comp_demo_wc26/model-summary")

    assert response.status_code == 200
    payload = response.json()
    assert payload["competition"]["id"] == "comp_demo_wc26"
    assert payload["matches_predicted"] == 3
    assert payload["upcoming_matches"] == 3
    assert payload["completed_matches"] == 3
    assert payload["model_versions"] == ["wdl_snapshot_v0"]
    assert payload["feature_versions"] == ["stage5_chemistry_matchup_v0"]
    assert payload["calibration_versions"] == ["uncalibrated_v0"]
    assert payload["data_completeness"] > 0


def test_tournament_metrics_are_computed_from_stored_prediction_snapshots(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_scored_tournament_predictions(db_session)
    prediction = db_session.scalars(select(MatchPrediction).order_by(MatchPrediction.id)).first()
    assert prediction is not None
    prediction.p_home = 0.99
    prediction.p_draw = 0.005
    prediction.p_away = 0.005
    db_session.commit()

    response = client.get("/api/tournaments/comp_demo_wc26/model-summary")

    assert response.status_code == 200
    payload = response.json()
    serialized = payload["best_predictions"] + payload["worst_predictions"]
    assert serialized
    assert any(row["probabilities"]["p_home"] == 0.99 for row in serialized)
    assert payload["log_loss"] is not None
    assert payload["multiclass_brier"] is not None
    assert isinstance(payload["draw_calibration_error"], float)
    assert isinstance(payload["home_calibration_error"], float)
    assert isinstance(payload["away_calibration_error"], float)


def test_tournament_data_quality_warns_for_missing_predictions(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    response = client.get("/api/tournaments/comp_demo_wc26/data-quality")

    assert response.status_code == 200
    payload = response.json()
    assert payload["health_status"] in {"warning", "stale", "broken"}
    assert payload["prediction_coverage"] == 0
    assert any(warning["code"] == "missing_predictions" for warning in payload["warnings"])


def test_tournament_snapshot_quality_ignores_historical_backtests(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_tournament_predictions(db_session)
    completed_matches = db_session.scalars(
        select(Match).where(Match.status == "final").order_by(Match.kickoff_at.asc())
    ).all()
    run = PredictionRun(
        id="run_historical_backtest_quality",
        model_version="historical_backtest_v0",
        feature_version="stage7_training_backfill_v0",
        calibration_version="uncalibrated_v0",
        started_at=PREDICTED_AT,
        completed_at=PREDICTED_AT,
        status="completed",
        metadata_json={},
    )
    db_session.add(run)
    for match in completed_matches:
        db_session.add(
            MatchPrediction(
                id=f"pred_backtest_{match.id}",
                match_id=match.id,
                prediction_run_id=run.id,
                model_version=run.model_version,
                feature_version=run.feature_version,
                calibration_version=run.calibration_version,
                predicted_at=match.kickoff_at,
                prediction_type="historical_backtest",
                raw_p_home=0.45,
                raw_p_draw=0.25,
                raw_p_away=0.30,
                p_home=0.45,
                p_draw=0.25,
                p_away=0.30,
                predicted_class="H",
                confidence="medium",
                entropy=1.0,
                is_calibrated=False,
                status="scored",
                result_wdl=match.target_wdl,
                log_loss=0.8,
                brier_score=0.5,
                ranked_probability_score=0.4,
            )
        )
    db_session.commit()

    response = client.get("/api/tournaments/comp_demo_wc26/data-quality")

    assert response.status_code == 200
    payload = response.json()
    assert payload["lineup_snapshot_coverage"] == 1
    assert payload["feature_snapshot_coverage"] == 1
    warning_codes = {warning["code"] for warning in payload["warnings"]}
    assert "lineup_snapshot_coverage_low" not in warning_codes
    assert "feature_snapshot_coverage_low" not in warning_codes


def test_tournament_scoreline_sampler_uses_realistic_goal_distribution(
    db_session: Session,
) -> None:
    seed_tournament_predictions(db_session)
    match = db_session.scalars(
        select(Match).where(Match.status == "scheduled").order_by(Match.kickoff_at.asc())
    ).first()
    assert match is not None
    prediction = db_session.scalars(
        select(MatchPrediction).where(MatchPrediction.match_id == match.id)
    ).first()
    assert prediction is not None
    prediction.p_home = 0.52
    prediction.p_draw = 0.24
    prediction.p_away = 0.24
    db_session.commit()

    scorelines = {
        simulated_scoreline(match, {match.id: prediction}, Random(seed))
        for seed in range(80)
    }

    assert len(scorelines) > 3
    assert any(home + away >= 3 for home, away in scorelines)
