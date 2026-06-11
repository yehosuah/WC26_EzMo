from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import Match
from app.predictions.service import run_prediction_snapshots


def test_api_matches_returns_paginated_sorted_filtered_view_models(
    client: TestClient, db_session: Session
) -> None:
    seed_demo_data(db_session)

    response = client.get(
        "/api/matches",
        params={
            "competition": "demo_wc26",
            "status": "scheduled",
            "sort": "kickoff_at",
            "direction": "asc",
            "page": 1,
            "page_size": 2,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["page"] == 1
    assert payload["page_size"] == 2
    assert payload["total"] >= 2
    assert len(payload["items"]) == 2
    assert [item["status"] for item in payload["items"]] == ["scheduled", "scheduled"]
    assert [item["result"]["target_wdl"] for item in payload["items"]] == [None, None]
    assert payload["items"][0]["kickoff_at"] <= payload["items"][1]["kickoff_at"]
    assert set(payload["items"][0]) >= {
        "match_id",
        "kickoff_at",
        "competition",
        "stage",
        "round",
        "home_team",
        "away_team",
        "status",
        "result",
        "neutral_site",
    }


def test_api_matches_filters_target_wdl_and_date_range(
    client: TestClient, db_session: Session
) -> None:
    seed_demo_data(db_session)

    response = client.get(
        "/api/matches",
        params={
            "target_wdl": "H",
            "date_from": datetime(2026, 6, 1, tzinfo=timezone.utc).isoformat(),
            "date_to": datetime(2026, 6, 30, tzinfo=timezone.utc).isoformat(),
            "sort": "target_wdl",
            "direction": "asc",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] >= 1
    assert all(item["result"]["target_wdl"] == "H" for item in payload["items"])


def test_api_match_detail_returns_identity_and_status(
    client: TestClient, db_session: Session
) -> None:
    seed_demo_data(db_session)

    list_response = client.get("/api/matches", params={"page_size": 1})
    match_id = list_response.json()["items"][0]["match_id"]

    response = client.get(f"/api/matches/{match_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["match_id"] == match_id
    assert payload["competition"]["name"]
    assert payload["home_team"]["name"]
    assert payload["away_team"]["name"]
    assert payload["status"] in {"scheduled", "final"}


def test_api_match_detail_returns_lineup_status_and_warnings(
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

    response = client.get(f"/api/matches/{match.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["lineup"]["status"] in {"expected", "confirmed", "unavailable"}
    assert payload["lineup"]["home"]["status"] in {"expected", "confirmed", "unavailable"}
    assert payload["lineup"]["away"]["status"] in {"expected", "confirmed", "unavailable"}
    assert set(payload["lineup"]["features"]) >= {
        "expected_xi_value_home",
        "expected_xi_value_away",
        "xi_value_diff",
        "attack_value_vs_defense_diff",
        "midfield_value_diff",
        "gk_value_diff",
        "expected_missing_value_home",
        "expected_missing_value_away",
        "lineup_certainty_home",
        "lineup_certainty_away",
        "lineup_certainty_diff",
    }
    warning_codes = {warning["code"] for warning in payload["lineup"]["warnings"]}
    assert warning_codes & {
        "missing_player_values",
        "missing_recent_minutes",
        "incomplete_squad_mapping",
        "rejected_future_confirmed_lineup",
        "rejected_post_match_lineup",
    }


def test_api_match_detail_returns_stage5_chemistry_and_matchups(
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

    response = client.get(f"/api/matches/{match.id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["chemistry"]["status"] in {"available", "unavailable"}
    assert payload["matchups"]["status"] in {"available", "unavailable"}
    assert payload["chemistry"]["feature_version"] == "chemistry_v0"
    assert payload["matchups"]["feature_version"] == "matchup_v0"
    assert set(payload["chemistry"]["features"]) >= {
        "lineup_chemistry_diff",
        "defensive_chemistry_diff",
        "midfield_chemistry_diff",
        "attacking_chemistry_diff",
        "central_spine_continuity_diff",
    }
    assert set(payload["matchups"]["features"]) >= {
        "left_side_matchup",
        "right_side_matchup",
        "central_matchup",
        "set_piece_matchup",
        "transition_matchup",
    }


def test_api_match_components_endpoint_returns_stage5_components(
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

    response = client.get(f"/api/matches/{match.id}/components")

    assert response.status_code == 200
    payload = response.json()
    component_names = {component["component_name"] for component in payload}
    assert {"chemistry", "matchup"} <= component_names
    chemistry = next(component for component in payload if component["component_name"] == "chemistry")
    assert chemistry["weight"] == 0.0
    assert chemistry["details"]["included_in_blender"] is False
