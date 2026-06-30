from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.data_health import source_health_payload
from app.api.ops import source_health_problem_count
from app.ingestion.seed_demo import seed_demo_data
from app.ingestion.sync import run_source_sync
from app.models import Lineup, MatchPrediction, PlayerAvailabilitySnapshot, SourceSyncRun
from app.predictions.service import run_prediction_snapshots


def seed_required_core_sources(db_session: Session) -> None:
    seed_demo_data(db_session)
    for source_key in [
        "fixture_sync",
        "result_sync",
        "lineup_sync",
        "player_value_sync",
        "elo_sync",
    ]:
        run_source_sync(db_session, source_key)


def test_optional_integration_warnings_are_visible_but_not_readiness_blocking(
    db_session: Session,
    monkeypatch,
) -> None:
    seed_required_core_sources(db_session)
    monkeypatch.delenv("FOOTBALL_DATA_API_TOKEN", raising=False)
    monkeypatch.delenv("WC26_ENABLE_FRAGILE_SOURCES", raising=False)
    run_source_sync(db_session, "football_data_org")
    run_source_sync(db_session, "soccerdata_fbref")

    payload = source_health_payload(db_session)

    rows = {source["source_key"]: source for source in payload["sources"]}
    assert rows["football_data_org"]["status"] == "warning"
    assert rows["football_data_org"]["readiness_blocking"] is False
    assert rows["football_data_org"]["readiness_impact"] == "optional_caveat"
    assert rows["soccerdata_fbref"]["status"] == "warning"
    assert rows["soccerdata_fbref"]["readiness_blocking"] is False
    assert rows["soccerdata_fbref"]["readiness_impact"] == "optional_caveat"
    assert payload["summary"]["warning"] >= 2
    assert payload["summary"]["blocking_problem_count"] == 0
    assert payload["summary"]["caveat_count"] >= 2
    assert source_health_problem_count(payload) == 0


def test_required_fixture_failure_blocks_source_health_readiness(
    db_session: Session,
) -> None:
    seed_required_core_sources(db_session)
    attempted_at = datetime.now(timezone.utc)
    db_session.add(
        SourceSyncRun(
            id="required-fixture-sync-failed",
            source_key="fixture_sync",
            source_type="fixtures",
            status="failed",
            started_at=attempted_at,
            completed_at=attempted_at,
            records_seen=0,
            records_created=0,
            records_updated=0,
            error_message="provider down",
            metadata_json={},
        )
    )
    db_session.flush()

    payload = source_health_payload(db_session)

    fixture_row = next(
        source for source in payload["sources"] if source["source_key"] == "fixture_sync"
    )
    assert fixture_row["status"] == "broken"
    assert fixture_row["readiness_blocking"] is True
    assert fixture_row["readiness_impact"] == "blocking"
    assert payload["summary"]["blocking_problem_count"] == 1
    assert source_health_problem_count(payload) == 1


def test_source_health_names_missing_official_availability_provider_without_fake_rows(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    payload = source_health_payload(db_session)

    rows = {source["source_key"]: source for source in payload["sources"]}
    provider_row = rows["official_player_availability_provider"]
    assert provider_row["status"] == "warning"
    assert provider_row["source_type"] == "availability"
    assert provider_row["readiness_blocking"] is False
    assert provider_row["readiness_impact"] == "optional_caveat"
    assert "official player availability provider" in provider_row["message"].lower()
    assert "not been synced" in provider_row["message"]
    assert db_session.query(PlayerAvailabilitySnapshot).count() == 0


def test_source_health_names_missing_official_lineup_provider_without_fake_rows(
    db_session: Session,
) -> None:
    payload = source_health_payload(db_session)

    rows = {source["source_key"]: source for source in payload["sources"]}
    provider_row = rows["official_lineup_provider"]
    core_lineup_row = rows["lineup_sync"]
    assert provider_row["status"] == "warning"
    assert provider_row["source_type"] == "lineups"
    assert provider_row["readiness_blocking"] is False
    assert provider_row["readiness_impact"] == "optional_caveat"
    assert "official lineup provider" in provider_row["message"].lower()
    assert "not been synced" in provider_row["message"]
    assert core_lineup_row["readiness_required"] is True
    assert core_lineup_row["readiness_blocking"] is True
    assert core_lineup_row["readiness_impact"] == "blocking"
    assert db_session.query(Lineup).count() == 0


def test_source_health_payload_does_not_materialize_prediction_rows(
    db_session: Session,
    monkeypatch,
) -> None:
    seed_demo_data(db_session)
    original_scalars = db_session.scalars

    def rejecting_prediction_row_load(statement, *args, **kwargs):
        for description in getattr(statement, "column_descriptions", []):
            if (
                description.get("entity") is MatchPrediction
                and description.get("expr") is MatchPrediction
            ):
                raise AssertionError(
                    "source health should use aggregate prediction queries"
                )
        return original_scalars(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "scalars", rejecting_prediction_row_load)

    payload = source_health_payload(db_session)

    assert payload["summary"]["total"] >= 5


def test_ops_readiness_source_health_passes_with_optional_source_caveats(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    seed_required_core_sources(db_session)
    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    monkeypatch.delenv("FOOTBALL_DATA_API_TOKEN", raising=False)
    monkeypatch.delenv("WC26_ENABLE_FRAGILE_SOURCES", raising=False)
    run_source_sync(db_session, "football_data_org")
    run_source_sync(db_session, "soccerdata_fbref")

    response = client.get("/api/ops/readiness")

    assert response.status_code == 200
    payload = response.json()
    checks = {check["code"]: check for check in payload["checks"]}
    assert checks["source_health"]["status"] == "passed"
    assert checks["source_health"]["count"] == 0
    assert payload["summary"]["source_health_problems"] == 0
    assert payload["summary"]["source_health_caveats"] >= 2
