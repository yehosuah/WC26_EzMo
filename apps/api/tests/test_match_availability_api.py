from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import (
    Lineup,
    LineupFeatureSnapshot,
    LineupPlayer,
    Match,
    MatchPrediction,
    PlayerAvailabilitySnapshot,
    PredictionRun,
    TeamMembership,
)


def test_match_availability_labels_expected_xi_as_proxy_data(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    match = db_session.scalars(
        select(Match)
        .where(Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None
    seed_lineup_feature_snapshot(db_session, match)

    response = client.get(f"/api/matches/{match.id}/availability")

    assert response.status_code == 200
    payload = response.json()
    assert payload["match_id"] == match.id
    assert payload["source"]["status"] == "proxy"
    assert payload["source"]["is_official"] is False
    assert payload["home"]["source_status"] == "proxy"
    assert payload["away"]["source_status"] == "proxy"
    assert payload["home"]["rows"]
    assert payload["away"]["rows"]
    first_home_row = payload["home"]["rows"][0]
    assert first_home_row["source_status"] == "proxy"
    assert first_home_row["availability_source"] in {
        "derived_rating_metadata",
        "lineup_feature_snapshot",
        "unavailable",
    }
    warning_codes = {warning["code"] for warning in payload["warnings"]}
    assert "official_availability_feed_missing" in warning_codes
    assert "availability_proxy_source" in warning_codes
    assert any("not an official" in caveat for caveat in payload["caveats"])


def test_match_availability_uses_confirmed_lineups_as_official_starter_evidence(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    match = db_session.scalars(
        select(Match)
        .where(Match.status == "scheduled")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).first()
    assert match is not None
    seed_confirmed_lineups(db_session, match)

    response = client.get(f"/api/matches/{match.id}/availability")

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"]["status"] == "official"
    assert payload["source"]["source_key"] == "official_lineup_starter"
    assert payload["source"]["is_official"] is True
    assert payload["home"]["source_status"] == "official"
    assert payload["away"]["source_status"] == "official"
    assert len(payload["home"]["rows"]) == 11
    first_home_row = payload["home"]["rows"][0]
    assert first_home_row["source_status"] == "official"
    assert first_home_row["is_starter"] is True
    assert first_home_row["availability_status"] == "available"
    assert first_home_row["availability_source"] == "official_lineup_starter"
    warning_codes = {warning["code"] for warning in payload["warnings"]}
    assert "official_availability_feed_missing" not in warning_codes
    assert "official_lineup_starter_availability_limited" in warning_codes
    assert any("injury/suspension" in caveat for caveat in payload["caveats"])

    snapshots = db_session.scalars(
        select(PlayerAvailabilitySnapshot)
        .where(PlayerAvailabilitySnapshot.match_id == match.id)
        .order_by(PlayerAvailabilitySnapshot.team_id.asc(), PlayerAvailabilitySnapshot.player_id.asc())
    ).all()
    assert len(snapshots) == 22
    assert {snapshot.source for snapshot in snapshots} == {"official_lineup_starter"}
    assert {snapshot.source_type for snapshot in snapshots} == {"official"}
    assert {snapshot.status for snapshot in snapshots} == {"available"}

    second_response = client.get(f"/api/matches/{match.id}/availability")

    assert second_response.status_code == 200
    stored_count = db_session.scalar(
        select(func.count())
        .select_from(PlayerAvailabilitySnapshot)
        .where(PlayerAvailabilitySnapshot.match_id == match.id)
    )
    assert stored_count == 22


def test_match_availability_returns_unavailable_without_snapshot_or_feed(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    match = db_session.scalars(
        select(Match)
        .where(Match.source_match_id == "wc26-005")
        .order_by(Match.kickoff_at.asc(), Match.id.asc())
    ).one()

    response = client.get(f"/api/matches/{match.id}/availability")

    assert response.status_code == 200
    payload = response.json()
    assert payload["source"]["status"] == "unavailable"
    assert payload["home"]["source_status"] == "unavailable"
    assert payload["away"]["source_status"] == "unavailable"
    assert payload["home"]["rows"] == []
    assert payload["away"]["rows"] == []
    warning_codes = {warning["code"] for warning in payload["warnings"]}
    assert "availability_snapshot_missing" in warning_codes
    assert "official_availability_feed_missing" in warning_codes
    assert any("No player_availability_snapshots" in caveat for caveat in payload["caveats"])
    assert any("official player availability provider" in caveat.lower() for caveat in payload["caveats"])


def seed_lineup_feature_snapshot(db_session: Session, match: Match) -> None:
    predicted_at = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
    db_session.add(
        PredictionRun(
            id="availability-test-run",
            model_version="test_model",
            feature_version="test_features",
            calibration_version="test_calibration",
            run_kind="live",
            started_at=predicted_at,
            completed_at=predicted_at,
            status="completed",
            metadata_json={},
        )
    )
    db_session.add(
        MatchPrediction(
            id="availability-test-prediction",
            match_id=match.id,
            prediction_run_id="availability-test-run",
            model_version="test_model",
            feature_version="test_features",
            calibration_version="test_calibration",
            predicted_at=predicted_at,
            prediction_type="scheduled",
            raw_p_home=0.4,
            raw_p_draw=0.3,
            raw_p_away=0.3,
            p_home=0.4,
            p_draw=0.3,
            p_away=0.3,
            predicted_class="H",
            confidence="low",
            entropy=1.0,
            is_calibrated=False,
            status="current",
        )
    )
    db_session.add(
        LineupFeatureSnapshot(
            id="availability-test-lineup-snapshot",
            match_prediction_id="availability-test-prediction",
            match_id=match.id,
            prediction_time_utc=predicted_at,
            home_status="expected",
            away_status="expected",
            home_formation="4-3-3",
            away_formation="4-2-3-1",
            expected_xi_value_home=1.0,
            expected_xi_value_away=1.0,
            xi_value_diff=0.0,
            attack_value_vs_defense_diff=0.0,
            midfield_value_diff=0.0,
            gk_value_diff=0.0,
            expected_missing_value_home=0.0,
            expected_missing_value_away=0.0,
            lineup_certainty_home=0.5,
            lineup_certainty_away=0.5,
            lineup_certainty_diff=0.0,
            features_json={
                "home": team_payload(match.home_team_id, "home-test-player", "available"),
                "away": team_payload(match.away_team_id, "away-test-player", None),
                "features": {},
                "warnings": [],
                "player_impacts": [],
            },
            created_at=predicted_at,
        )
    )
    db_session.commit()


def seed_confirmed_lineups(db_session: Session, match: Match) -> None:
    published_at = match.kickoff_at - timedelta(minutes=60)
    for side, team_id in (("home", match.home_team_id), ("away", match.away_team_id)):
        lineup = Lineup(
            id=f"availability-official-{side}",
            match_id=match.id,
            team_id=team_id,
            status="confirmed",
            formation="4-3-3",
            as_of_date=published_at,
            source="fifa_match_centre",
        )
        db_session.add(lineup)
        memberships = db_session.scalars(
            select(TeamMembership)
            .where(TeamMembership.team_id == team_id)
            .order_by(TeamMembership.shirt_number.asc(), TeamMembership.player_id.asc())
            .limit(11)
        ).all()
        assert len(memberships) == 11
        for sort_order, membership in enumerate(memberships, start=1):
            db_session.add(
                LineupPlayer(
                    id=f"{lineup.id}-player-{sort_order}",
                    lineup_id=lineup.id,
                    team_id=team_id,
                    player_id=membership.player_id,
                    is_starter=True,
                    position="CM",
                    position_group="CM",
                    sort_order=sort_order,
                    minutes=None,
                )
            )
    db_session.commit()


def team_payload(
    team_id: str,
    player_id: str,
    availability_status: str | None,
) -> dict[str, object]:
    return {
        "team_id": team_id,
        "status": "expected",
        "formation": "4-3-3",
        "warnings": [],
        "starters": [
            {
                "player_id": player_id,
                "player_name": player_id.replace("-", " ").title(),
                "team_id": team_id,
                "position_group": "CM",
                "assigned_position": "CM",
                "start_score": 0.72,
                "projected_xi_probability": 0.8,
                "availability_status": availability_status,
            }
        ],
    }
