from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import ModelAlert
from app.predictions.service import run_prediction_snapshots
from app.tournaments.rules import (
    KnockoutAssumptions,
    TeamStandingState,
    knockout_advancement_probabilities,
    rank_group_standings,
)


def test_group_standings_use_fifa_ordered_tiebreakers() -> None:
    rows = [
        TeamStandingState(
            team_id="b",
            points=4,
            goal_difference=1,
            goals_for=3,
            fair_play_points=0,
        ),
        TeamStandingState(
            team_id="a",
            points=4,
            goal_difference=2,
            goals_for=2,
            fair_play_points=0,
        ),
        TeamStandingState(
            team_id="c",
            points=4,
            goal_difference=2,
            goals_for=4,
            fair_play_points=0,
        ),
    ]

    ranked = rank_group_standings(rows)

    assert [row.team_id for row in ranked] == ["c", "a", "b"]


def test_knockout_draw_advancement_uses_extra_time_and_penalty_assumptions() -> None:
    assumptions = KnockoutAssumptions(
        extra_time_home_advancement=0.55,
        extra_time_away_advancement=0.45,
        penalty_home_advancement=0.50,
        penalty_away_advancement=0.50,
        extra_time_resolution_rate=0.35,
    )

    probabilities = knockout_advancement_probabilities(
        p_home_90=0.40,
        p_draw_90=0.30,
        p_away_90=0.30,
        assumptions=assumptions,
    )

    assert probabilities["home_advancement"] > 0.40
    assert probabilities["away_advancement"] > 0.30
    assert probabilities["home_advancement"] + probabilities["away_advancement"] == 1.0


def test_tournament_simulation_api_exposes_paths_and_assumptions(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    response = client.get("/api/tournaments/comp_demo_wc26/simulation")

    assert response.status_code == 200
    payload = response.json()
    assert payload["assumptions"]["target"] == "90_minute_regulation_wdl"
    assert payload["assumptions"]["knockout_draw_policy"] == "extra_time_then_penalties"
    assert payload["team_paths"]
    assert {"group_rank", "advance_group", "knockout_path"} <= set(payload["team_paths"][0])


def test_data_health_persists_model_alert_rows_for_source_quality(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    from app.ingestion.sync import run_source_sync

    monkeypatch.delenv("FOOTBALL_DATA_API_TOKEN", raising=False)
    run_source_sync(db_session, "football_data_org")

    response = client.get("/api/data-health")

    assert response.status_code == 200
    alert = db_session.scalars(
        select(ModelAlert).where(ModelAlert.alert_type == "data_freshness")
    ).first()
    assert alert is not None
    assert alert.model_key == "data_ingestion"
    assert alert.details_json["source_key"] == "football_data_org"
