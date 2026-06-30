from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import Lineup, LineupPlayer, Match, MatchPrediction, TeamMembership
from app.predictions.service import run_prediction_snapshots


PREDICTED_AT = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)


def test_import_fresh_complete_player_availability_snapshots_removes_availability_blocker(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    match = prediction.match

    import_payload = availability_import_payload(prediction, as_of=PREDICTED_AT)

    before_response = client.get(f"/api/matches/{match.id}/prediction")
    assert before_response.status_code == 200
    before_warning_codes = {
        warning["code"] for warning in before_response.json()["warnings"]
    }
    assert "official_availability_feed_missing" in before_warning_codes

    response = client.post(
        f"/api/matches/{match.id}/availability/snapshots/import",
        json=import_payload,
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["match_id"] == match.id
    assert payload["source"] == "manual_matchday_availability"
    assert payload["source_type"] == "manual"
    assert payload["created_count"] == len(import_payload["rows"])
    assert payload["updated_count"] == 0
    assert payload["freshness_status"] == "fresh"
    assert payload["completeness_status"] == "complete"
    assert payload["warnings"] == []

    second_response = client.post(
        f"/api/matches/{match.id}/availability/snapshots/import",
        json=import_payload,
    )

    assert second_response.status_code == 200
    assert second_response.json()["created_count"] == 0
    assert second_response.json()["updated_count"] == len(import_payload["rows"])
    stored_count = db_session.execute(
        text("SELECT COUNT(*) FROM player_availability_snapshots")
    ).scalar_one()
    assert stored_count == len(import_payload["rows"])

    availability_response = client.get(f"/api/matches/{match.id}/availability")

    assert availability_response.status_code == 200
    availability = availability_response.json()
    assert availability["source"]["status"] == "manual"
    assert availability["source"]["source_key"] == "manual_matchday_availability"
    assert availability["source"]["is_official"] is False
    assert availability["home"]["source_status"] == "manual"
    assert availability["away"]["source_status"] == "manual"
    first_row = availability["home"]["rows"][0]
    assert first_row["availability_status"] == "available"
    assert first_row["availability_source"] == "manual_matchday_availability"
    assert first_row["source_status"] == "manual"
    assert first_row["confidence"] == pytest.approx(0.93)
    warning_codes = {warning["code"] for warning in availability["warnings"]}
    assert "official_availability_feed_missing" not in warning_codes

    prediction_response = client.get(f"/api/matches/{match.id}/prediction")

    assert prediction_response.status_code == 200
    prediction_payload = prediction_response.json()
    prediction_warning_codes = {
        warning["code"] for warning in prediction_payload["warnings"]
    }
    assert "official_availability_feed_missing" not in prediction_warning_codes
    assert "player_availability_snapshots_incomplete" not in prediction_warning_codes
    assert "player_availability_snapshots_stale" not in prediction_warning_codes


def test_current_prediction_rows_use_fresh_availability_snapshots(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)

    response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=availability_import_payload(prediction, as_of=PREDICTED_AT),
    )
    assert response.status_code == 200

    current_response = client.get("/api/predictions/current")

    assert current_response.status_code == 200
    current_payload = current_response.json()
    current_row = next(
        row for row in current_payload["items"] if row["match_id"] == prediction.match_id
    )
    warning_codes = {warning["code"] for warning in current_row["warnings"]}
    assert "official_availability_feed_missing" not in warning_codes
    assert "player_availability_snapshots_incomplete" not in warning_codes
    assert "player_availability_snapshots_stale" not in warning_codes


def test_official_lineup_starter_snapshots_clear_missing_availability_blocker_with_caveat(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    match = prediction.match
    seed_official_confirmed_lineups(
        db_session,
        match,
        published_at=PREDICTED_AT - timedelta(minutes=30),
    )

    availability_response = client.get(f"/api/matches/{match.id}/availability")

    assert availability_response.status_code == 200
    assert availability_response.json()["source"]["source_key"] == "official_lineup_starter"
    stored_count = db_session.execute(
        text("SELECT COUNT(*) FROM player_availability_snapshots WHERE match_id = :match_id"),
        {"match_id": match.id},
    ).scalar_one()
    assert stored_count == 22

    prediction_response = client.get(f"/api/matches/{match.id}/prediction")

    assert prediction_response.status_code == 200
    payload = prediction_response.json()
    warnings = {warning["code"]: warning for warning in payload["warnings"]}
    assert "official_availability_feed_missing" not in warnings
    assert "player_availability_snapshots_incomplete" not in warnings
    assert "player_availability_snapshots_stale" not in warnings
    assert "official_lineup_starter_availability_limited" in warnings
    assert "non-starters" in warnings["official_lineup_starter_availability_limited"]["message"]


def test_availability_import_preserves_provider_caveats(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    payload = availability_import_payload(prediction, as_of=PREDICTED_AT)
    payload["source"] = "provider_matchday_availability"
    payload["source_type"] = "provider"
    payload["provider"] = "Provider Matchday Availability"
    payload["rows"][0]["status"] = "doubtful"
    payload["rows"][0]["reason"] = "Provider reports late fitness test"
    payload["rows"][0]["caveats"] = [
        "Provider did not publish expected return timestamp.",
    ]

    response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=payload,
    )

    assert response.status_code == 200
    availability_response = client.get(f"/api/matches/{prediction.match_id}/availability")
    assert availability_response.status_code == 200
    availability = availability_response.json()
    assert availability["source"]["status"] == "provider"
    rows = availability["home"]["rows"] + availability["away"]["rows"]
    doubtful_row = next(row for row in rows if row["availability_status"] == "doubtful")
    assert doubtful_row["availability_source"] == "provider_matchday_availability"
    assert "Provider did not publish expected return timestamp." in doubtful_row["caveats"]


def test_stale_availability_snapshots_keep_prediction_readiness_blocked(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    stale_as_of = PREDICTED_AT - timedelta(hours=7)

    import_response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=availability_import_payload(prediction, as_of=stale_as_of),
    )
    assert import_response.status_code == 200
    assert import_response.json()["freshness_status"] == "stale"

    response = client.get(f"/api/matches/{prediction.match_id}/prediction")

    assert response.status_code == 200
    payload = response.json()
    warnings = {warning["code"]: warning for warning in payload["warnings"]}
    assert payload["publication_readiness"] == "blocked"
    assert warnings["player_availability_snapshots_stale"]["severity"] == "critical"
    assert "6 hour" in warnings["player_availability_snapshots_stale"]["message"]


def test_incomplete_availability_snapshots_keep_prediction_readiness_blocked(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    home_team_id = prediction.match.home_team_id
    partial_payload = availability_import_payload(
        prediction,
        as_of=PREDICTED_AT,
        include_team_ids={home_team_id},
    )

    import_response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=partial_payload,
    )
    assert import_response.status_code == 200
    assert import_response.json()["completeness_status"] == "incomplete"

    response = client.get(f"/api/matches/{prediction.match_id}/prediction")

    assert response.status_code == 200
    payload = response.json()
    warnings = {warning["code"]: warning for warning in payload["warnings"]}
    assert payload["publication_readiness"] == "blocked"
    assert warnings["player_availability_snapshots_incomplete"]["severity"] == "critical"
    assert prediction.match.away_team_id in warnings["player_availability_snapshots_incomplete"]["message"]


def test_availability_import_rejects_player_rows_outside_match_teams(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    payload = availability_import_payload(prediction, as_of=PREDICTED_AT)
    payload["rows"][0]["team_id"] = "team_that_is_not_in_this_match"

    response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=payload,
    )

    assert response.status_code == 422
    assert "team_that_is_not_in_this_match" in response.text


def test_availability_import_rejects_leaky_metadata(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    payload = availability_import_payload(prediction, as_of=PREDICTED_AT)
    payload["rows"][0]["metadata"] = {
        "api_token": "Bearer should-not-enter-durable-snapshots",
    }

    response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=payload,
    )

    assert response.status_code == 422
    assert "metadata key api_token is not allowed" in response.text


def test_availability_import_rejects_unknown_extra_fields(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    payload = availability_import_payload(prediction, as_of=PREDICTED_AT)
    payload["rows"][0]["raw_payload"] = {"api_token": "should-not-be-ignored"}

    response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=payload,
    )

    assert response.status_code == 422
    assert "raw_payload" in response.text
    assert "Extra inputs are not permitted" in response.text


def test_availability_import_rejects_leaky_text_fields(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    cases = [
        ("provider", lambda payload: payload.update({"provider": "Bearer provider-secret"})),
        ("rows[0].reason", lambda payload: payload["rows"][0].update({"reason": "Bearer row-secret"})),
        ("rows[0].severity", lambda payload: payload["rows"][0].update({"severity": "token=row-secret"})),
        ("rows[0].source_record_id", lambda payload: payload["rows"][0].update({"source_record_id": "Bearer row-secret"})),
        ("rows[0].caveats[0]", lambda payload: payload["rows"][0].update({"caveats": ["Bearer row-secret"]})),
        ("rows[0].metadata.evidence", lambda payload: payload["rows"][0].update({"metadata": {"evidence": "Bearer row-secret"}})),
    ]
    for expected_path, mutate in cases:
        payload = availability_import_payload(prediction, as_of=PREDICTED_AT)
        mutate(payload)

        response = client.post(
            f"/api/matches/{prediction.match_id}/availability/snapshots/import",
            json=payload,
        )

        assert response.status_code == 422, expected_path
        assert expected_path in response.text


def test_availability_import_upserts_when_source_type_changes_for_same_identity(
    client: TestClient,
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    run_prediction_snapshots(db_session, predicted_at=PREDICTED_AT)
    prediction = first_current_prediction(db_session)
    payload = availability_import_payload(prediction, as_of=PREDICTED_AT)
    payload["source"] = "shared_availability_source"

    first_response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=payload,
    )
    assert first_response.status_code == 200
    assert first_response.json()["created_count"] == len(payload["rows"])

    payload["source_type"] = "provider"
    second_response = client.post(
        f"/api/matches/{prediction.match_id}/availability/snapshots/import",
        json=payload,
    )

    assert second_response.status_code == 200
    assert second_response.json()["created_count"] == 0
    assert second_response.json()["updated_count"] == len(payload["rows"])
    stored_count = db_session.execute(
        text("SELECT COUNT(*) FROM player_availability_snapshots")
    ).scalar_one()
    assert stored_count == len(payload["rows"])


def first_current_prediction(db_session: Session) -> MatchPrediction:
    prediction = db_session.scalars(
        select(MatchPrediction)
        .join(Match)
        .where(
            MatchPrediction.status == "current",
            MatchPrediction.prediction_type != "historical_backtest",
            Match.status == "scheduled",
        )
        .order_by(Match.kickoff_at.asc(), MatchPrediction.id.asc())
    ).first()
    assert prediction is not None
    assert prediction.lineup_snapshot is not None
    return prediction


def availability_import_payload(
    prediction: MatchPrediction,
    *,
    as_of: datetime,
    include_team_ids: set[str] | None = None,
) -> dict[str, Any]:
    snapshot = prediction.lineup_snapshot
    assert snapshot is not None
    rows: list[dict[str, Any]] = []
    features = snapshot.features_json
    for side in ("home", "away"):
        team = features[side]
        assert isinstance(team, dict)
        team_id = str(team["team_id"])
        if include_team_ids is not None and team_id not in include_team_ids:
            continue
        starters = team["starters"]
        assert isinstance(starters, list)
        for starter in starters:
            assert isinstance(starter, dict)
            rows.append(
                {
                    "player_id": str(starter["player_id"]),
                    "team_id": team_id,
                    "status": "available",
                    "reason": "Cleared by manual matchday availability import",
                    "severity": None,
                    "expected_return_at": None,
                    "source_record_id": f"{prediction.match_id}-{starter['player_id']}",
                    "confidence": 0.93,
                    "metadata": {
                        "provider_status": "available",
                        "lineup_side": side,
                    },
                }
            )
    return {
        "source": "manual_matchday_availability",
        "source_type": "manual",
        "as_of": as_of.isoformat(),
        "rows": rows,
    }


def seed_official_confirmed_lineups(
    db_session: Session,
    match: Match,
    *,
    published_at: datetime,
) -> None:
    for side, team_id in (("home", match.home_team_id), ("away", match.away_team_id)):
        lineup = Lineup(
            id=f"prediction-official-{side}",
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
