from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import Player, Team
from app.predictions.service import run_prediction_snapshots
from datetime import datetime, timezone


def test_api_players_returns_frontend_ready_player_rows(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    response = client.get("/api/players", params={"page_size": 5})

    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 1
    assert payload["page_size"] == 5
    assert payload["total"] >= 5
    assert payload["items"]
    row = payload["items"][0]
    assert set(row) >= {
        "player_id",
        "name",
        "primary_position",
        "position_group",
        "country_code",
        "current_team",
        "latest_market_value",
        "market_value_missing",
        "recent_minutes",
        "recent_starts",
    }


def test_api_player_detail_returns_values_memberships_and_recent_stats(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    player = db_session.scalars(select(Player).order_by(Player.id.asc())).first()
    assert player is not None

    response = client.get(f"/api/players/{player.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["player"]["player_id"] == player.id
    assert payload["memberships"]
    assert "latest_market_value" in payload
    assert "recent_stats" in payload


def test_api_team_squad_returns_active_player_memberships(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    team = db_session.scalars(select(Team).order_by(Team.id.asc())).first()
    assert team is not None

    response = client.get(f"/api/teams/{team.id}/squad")

    assert response.status_code == 200
    payload = response.json()
    assert payload["team"]["id"] == team.id
    assert payload["players"]
    assert all(player["current_team"]["id"] == team.id for player in payload["players"])


def test_api_team_chemistry_returns_latest_stage5_summary(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    team = db_session.scalars(select(Team).order_by(Team.id.asc())).first()
    assert team is not None

    response = client.get(f"/api/teams/{team.id}/chemistry")

    assert response.status_code == 200
    payload = response.json()
    assert payload["team"]["id"] == team.id
    assert payload["feature_version"] == "chemistry_v0"
    assert set(payload["summary"]) >= {
        "lineup_chemistry",
        "defensive_chemistry",
        "midfield_chemistry",
        "attacking_chemistry",
        "central_spine_continuity",
    }
    assert "pair_links" in payload
    assert "warnings" in payload
