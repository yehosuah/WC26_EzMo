from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.training_dataset import build_training_feature_rows
from app.ingestion.dynamic_ratings import build_dynamic_team_ratings
from app.ingestion.public_sources import (
    default_public_source_keys,
    provider_registry,
    source_cache_root,
)
from app.ingestion.seed_demo import seed_demo_data
from app.ingestion.sync import run_source_sync
from app.models import Lineup, PlayerAvailabilitySnapshot, PlayerMatchStat, SourceSyncRun, TeamRating


def test_public_source_registry_describes_default_optional_and_fragile_sources() -> None:
    registry = provider_registry()

    assert {
        "openfootball_worldcup",
        "openfootball_internationals",
        "openfootball_leagues",
        "statsbomb_open",
        "martj42_international_results",
        "world_football_elo",
        "soccerdata_fbref",
        "soccerdata_understat",
        "soccerdata_transfermarkt",
        "soccerdata_clubelo",
        "football_data_org",
        "api_football_free",
        "official_lineup_provider",
        "kaggle_public",
        "manual_public_import",
    } <= set(registry)
    assert "openfootball_worldcup" in default_public_source_keys()
    assert registry["football_data_org"].requires_key is True
    assert registry["soccerdata_fbref"].fragile is True
    assert registry["statsbomb_open"].coverage["xg"] == "event-derived"
    official_lineups = registry["official_lineup_provider"]
    assert official_lineups.source_type == "lineups"
    assert official_lineups.requires_key is True
    assert official_lineups.default_enabled is False
    assert official_lineups.coverage["official_xi"] == "official_starting_xi"
    assert official_lineups.coverage["bench"] == "official_bench"
    assert official_lineups.coverage["formation"] == "official_formation"
    assert official_lineups.coverage["publish_time"] == "official_publish_time"
    assert official_lineups.coverage["update_time"] == "official_update_time"


def test_public_source_cache_root_uses_env_override(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WC26_SOURCE_CACHE_ROOT", str(tmp_path / "sources"))

    assert source_cache_root() == tmp_path / "sources"


def test_optional_free_source_without_key_records_skipped_status(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.delenv("FOOTBALL_DATA_API_TOKEN", raising=False)

    run = run_source_sync(db_session, "football_data_org")

    assert run.status == "skipped_missing_key"
    assert run.records_seen == 0
    assert run.metadata_json["requires_key"] is True


def test_keyed_lineup_availability_source_is_skipped_until_client_exists(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.setenv("API_FOOTBALL_KEY", "test-key")

    run = run_source_sync(db_session, "api_football_free")

    assert run.status == "skipped_not_implemented"
    assert run.records_seen == 0
    assert "provider client is not implemented" in str(run.error_message)
    assert run.metadata_json["requires_key"] is True
    assert run.metadata_json["coverage"]["lineups"] == "free_plan_if_available"


def test_official_lineup_provider_missing_key_skips_without_fake_lineups(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.delenv("WC26_OFFICIAL_LINEUP_PROVIDER", raising=False)

    run = run_source_sync(db_session, "official_lineup_provider")

    assert run.status == "skipped_missing_key"
    assert run.source_type == "lineups"
    assert run.records_seen == 0
    assert run.records_created == 0
    assert run.metadata_json["requires_key"] is True
    assert run.metadata_json["coverage"]["official_xi"] == "official_starting_xi"
    assert db_session.query(Lineup).count() == 0


def test_official_lineup_provider_with_key_skips_until_client_exists_without_fake_lineups(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_OFFICIAL_LINEUP_PROVIDER", "test-provider")

    run = run_source_sync(db_session, "official_lineup_provider")

    assert run.status == "skipped_not_implemented"
    assert run.source_type == "lineups"
    assert run.records_seen == 0
    assert run.records_created == 0
    assert "provider client is not implemented" in str(run.error_message)
    assert run.metadata_json["requires_key"] is True
    assert run.metadata_json["coverage"]["bench"] == "official_bench"
    assert db_session.query(Lineup).count() == 0


def test_official_availability_provider_missing_key_skips_without_fake_snapshots(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.delenv("WC26_OFFICIAL_AVAILABILITY_PROVIDER", raising=False)

    run = run_source_sync(db_session, "official_player_availability_provider")

    assert run.status == "skipped_missing_key"
    assert run.source_type == "availability"
    assert run.records_seen == 0
    assert run.records_created == 0
    assert run.metadata_json["requires_key"] is True
    assert run.metadata_json["coverage"]["injuries"] == "official_or_contracted_provider_feed"
    assert db_session.query(PlayerAvailabilitySnapshot).count() == 0


def test_official_availability_provider_with_key_skips_without_fake_snapshots(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.setenv("WC26_OFFICIAL_AVAILABILITY_PROVIDER", "test-provider")

    run = run_source_sync(db_session, "official_player_availability_provider")

    assert run.status == "skipped_not_implemented"
    assert run.source_type == "availability"
    assert run.records_seen == 0
    assert run.records_created == 0
    assert "provider client is not implemented" in str(run.error_message)
    assert run.metadata_json["coverage"]["status"] == "availability_snapshot_import"
    assert db_session.query(PlayerAvailabilitySnapshot).count() == 0


def test_data_health_reports_optional_skips_as_warning_not_broken(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.delenv("FOOTBALL_DATA_API_TOKEN", raising=False)
    run_source_sync(db_session, "football_data_org")

    response = client.get("/api/data-health")

    assert response.status_code == 200
    payload = response.json()
    row = next(
        source
        for source in payload["source_statuses"]
        if source["source_key"] == "football_data_org"
    )
    assert row["status"] == "warning"
    assert "skipped_missing_key" in row["message"]


def test_fragile_wrapper_source_disabled_by_default_records_skipped_status(
    db_session: Session,
    monkeypatch,
) -> None:
    monkeypatch.delenv("WC26_ENABLE_FRAGILE_SOURCES", raising=False)

    run = run_source_sync(db_session, "soccerdata_fbref")

    assert run.status == "skipped_disabled_fragile"
    assert run.records_seen == 0
    assert run.metadata_json["fragile"] is True


def test_no_key_public_source_writes_raw_cache_and_source_attributed_rows(
    db_session: Session,
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("WC26_SOURCE_CACHE_ROOT", str(tmp_path / "sources"))

    run = run_source_sync(db_session, "world_football_elo")

    assert run.status == "success"
    assert run.records_seen > 0
    assert any((tmp_path / "sources" / "world_football_elo").glob("*/provider.json"))
    rating = db_session.scalars(
        select(TeamRating).where(TeamRating.source == "world_football_elo")
    ).first()
    assert rating is not None
    assert rating.rating_type == "world_football_elo"
    assert rating.metadata_json["source_url"].startswith("https://eloratings.net")


def test_player_match_stat_metadata_json_persists_source_derived_extras(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    stat = db_session.scalars(select(PlayerMatchStat)).first()
    assert stat is not None
    stat.metadata_json = {
        "xg": 0.18,
        "assists": 1,
        "cards": {"yellow": 1, "red": 0},
        "club_team": "Public FC",
        "competition": "Demo Cup",
    }
    db_session.commit()

    persisted = db_session.get(PlayerMatchStat, stat.id)
    assert persisted is not None
    assert persisted.metadata_json["xg"] == 0.18
    assert persisted.metadata_json["club_team"] == "Public FC"


def test_dynamic_public_ratings_persist_overall_attack_and_defense(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    summary = build_dynamic_team_ratings(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    assert summary.matches_used == 3
    assert summary.rating_rows_written > 0
    ratings = db_session.scalars(
        select(TeamRating).where(TeamRating.source == "public_dynamic_rating")
    ).all()
    assert {"dynamic_overall", "dynamic_attack", "dynamic_defense"} <= {
        rating.rating_type for rating in ratings
    }
    assert all(
        rating.metadata_json["leakage_guard"]
        == "rating captured before applying this match result"
        for rating in ratings
    )


def test_training_rows_include_source_coverage_and_freshness_flags(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)
    build_dynamic_team_ratings(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    rows = build_training_feature_rows(
        db_session,
        as_of=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    assert rows
    row = rows[-1]
    assert row.features["has_team_rating_prior"] is True
    assert row.features["home_team_rating_age_days"] is not None
    assert row.features["away_team_rating_age_days"] is not None
    assert row.features["has_recent_team_stats_home"] in {True, False}
    assert row.features["has_external_consensus"] in {True, False}
    assert "team_match_stat_source_count" in row.features
    assert row.sources["source_coverage"] == "public_free_source_coverage_v0"
