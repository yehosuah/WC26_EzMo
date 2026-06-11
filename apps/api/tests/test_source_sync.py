from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.sync import registered_source_keys, run_source_sync
from app.models import Match, SourceSyncRun, TeamRating


def test_fixture_source_sync_persists_run_and_normalized_rows(db_session: Session) -> None:
    assert "fixture_sync" in registered_source_keys()

    run = run_source_sync(db_session, "fixture_sync")

    assert run.source_key == "fixture_sync"
    assert run.source_type == "fixtures"
    assert run.status == "success"
    assert run.completed_at is not None
    assert run.records_seen >= 104
    assert run.records_created > 0
    assert run.metadata_json["adapter"] == "WorldCup2026FixtureAdapter"
    assert run.metadata_json["categories"]["matches"] == 104
    assert db_session.scalar(select(func.count()).select_from(Match)) == 104

    stored_run = db_session.scalar(select(SourceSyncRun).where(SourceSyncRun.id == run.id))
    assert stored_run is not None
    assert stored_run.status == "success"


def test_rating_source_sync_loads_seed_ratings_and_updates_data_health(
    client: TestClient,
    db_session: Session,
) -> None:
    run = run_source_sync(db_session, "elo_sync")

    assert run.source_type == "ratings"
    assert run.records_seen >= 6
    assert db_session.scalar(select(func.count()).select_from(TeamRating)) >= 6

    response = client.get("/api/data-health")

    assert response.status_code == 200
    elo_status = next(row for row in response.json()["source_statuses"] if row["source_key"] == "elo_sync")
    assert elo_status["status"] == "healthy"
    assert elo_status["last_attempt_at"] is not None
    assert elo_status["records_seen"] == run.records_seen
