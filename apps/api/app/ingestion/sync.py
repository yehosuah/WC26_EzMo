from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain.ids import stable_entity_id
from app.ingestion.adapters import SourcePayload, get_source_adapter
from app.ingestion.adapters import registered_source_keys as adapter_source_keys
from app.ingestion.normalizer import (
    upsert_competition,
    upsert_lineup,
    upsert_lineup_player,
    upsert_match,
    upsert_player,
    upsert_player_match_stat,
    upsert_player_rating,
    upsert_player_value,
    upsert_season,
    upsert_standing_snapshot,
    upsert_team,
    upsert_team_membership,
    upsert_team_match_stat,
    upsert_team_rating,
    upsert_external_consensus_snapshot,
)
from app.ingestion.public_sources import SourceSyncSkipped
from app.models import (
    Competition,
    ExternalConsensusSnapshot,
    Lineup,
    LineupPlayer,
    Match,
    Player,
    PlayerMatchStat,
    PlayerRating,
    PlayerValue,
    Season,
    SourceSyncRun,
    StandingSnapshot,
    Team,
    TeamMembership,
    TeamMatchStat,
    TeamRating,
)


@dataclass(frozen=True)
class CategoryModel:
    payload_key: str
    model: type[object]


CATEGORY_MODELS = [
    CategoryModel("competitions", Competition),
    CategoryModel("seasons", Season),
    CategoryModel("teams", Team),
    CategoryModel("players", Player),
    CategoryModel("team_memberships", TeamMembership),
    CategoryModel("player_values", PlayerValue),
    CategoryModel("player_ratings", PlayerRating),
    CategoryModel("matches", Match),
    CategoryModel("player_match_stats", PlayerMatchStat),
    CategoryModel("team_match_stats", TeamMatchStat),
    CategoryModel("lineups", Lineup),
    CategoryModel("lineup_players", LineupPlayer),
    CategoryModel("team_ratings", TeamRating),
    CategoryModel("standings_snapshots", StandingSnapshot),
    CategoryModel("external_consensus_snapshots", ExternalConsensusSnapshot),
]


def registered_source_keys() -> list[str]:
    return adapter_source_keys()


def run_source_sync(db: Session, source_key: str) -> SourceSyncRun:
    adapter = get_source_adapter(source_key)
    started_at = datetime.now(timezone.utc)
    run = SourceSyncRun(
        id=stable_entity_id("sync_run", source_key, started_at.isoformat(), readable=source_key),
        source_key=source_key,
        source_type=adapter.source_type,
        status="running",
        started_at=started_at,
        metadata_json={"adapter": type(adapter).__name__},
    )
    db.add(run)
    db.commit()

    try:
        payload = adapter.fetch()
        before_counts = table_counts(db)
        apply_source_payload(db, payload)
        db.flush()
        after_counts = table_counts(db)
        created = sum(
            max(0, after_counts[item.payload_key] - before_counts[item.payload_key])
            for item in CATEGORY_MODELS
        )
        completed_run = db.get(SourceSyncRun, run.id)
        if completed_run is None:
            raise RuntimeError(f"Source sync run disappeared: {run.id}")
        completed_run.status = "success"
        completed_run.completed_at = datetime.now(timezone.utc)
        completed_run.records_seen = payload.records_seen
        completed_run.records_created = created
        completed_run.records_updated = max(0, payload.records_seen - created)
        completed_run.metadata_json = {
            "adapter": type(adapter).__name__,
            "categories": payload.category_counts,
        }
        db.commit()
        return completed_run
    except SourceSyncSkipped as exc:
        db.rollback()
        skipped_run = db.get(SourceSyncRun, run.id)
        if skipped_run is None:
            skipped_run = SourceSyncRun(
                id=run.id,
                source_key=source_key,
                source_type=adapter.source_type,
                status=exc.status,
                started_at=started_at,
            )
            db.add(skipped_run)
        skipped_run.status = exc.status
        skipped_run.completed_at = datetime.now(timezone.utc)
        skipped_run.records_seen = 0
        skipped_run.records_created = 0
        skipped_run.records_updated = 0
        skipped_run.error_message = exc.message
        skipped_run.metadata_json = {
            "adapter": type(adapter).__name__,
            **exc.metadata,
        }
        db.commit()
        return skipped_run
    except Exception as exc:
        db.rollback()
        failed_run = db.get(SourceSyncRun, run.id)
        if failed_run is None:
            failed_run = SourceSyncRun(
                id=run.id,
                source_key=source_key,
                source_type=adapter.source_type,
                status="failed",
                started_at=started_at,
                metadata_json={"adapter": type(adapter).__name__},
            )
            db.add(failed_run)
        failed_run.status = "failed"
        failed_run.completed_at = datetime.now(timezone.utc)
        failed_run.error_message = str(exc)
        db.commit()
        raise


def table_counts(db: Session) -> dict[str, int]:
    return {
        item.payload_key: db.scalar(select(func.count()).select_from(item.model)) or 0
        for item in CATEGORY_MODELS
    }


def apply_source_payload(db: Session, payload: SourcePayload) -> None:
    for competition in payload.competitions:
        upsert_competition(db, competition)
    db.flush()

    for season in payload.seasons:
        upsert_season(db, season)
    db.flush()

    for team in payload.teams:
        upsert_team(db, team)
    db.flush()

    for player in payload.players:
        upsert_player(db, player)
    db.flush()

    for membership in payload.team_memberships:
        upsert_team_membership(db, membership)
    db.flush()

    for player_value in payload.player_values:
        upsert_player_value(db, player_value)
    db.flush()

    for player_rating in payload.player_ratings:
        upsert_player_rating(db, player_rating)
    db.flush()

    for match in payload.matches:
        upsert_match(db, match)
    db.flush()

    for player_stat in payload.player_match_stats:
        upsert_player_match_stat(db, player_stat)
    db.flush()

    for team_stat in payload.team_match_stats:
        upsert_team_match_stat(db, team_stat)
    db.flush()

    for lineup in payload.lineups:
        upsert_lineup(db, lineup)
    db.flush()

    for lineup_player in payload.lineup_players:
        upsert_lineup_player(db, lineup_player)
    db.flush()

    for team_rating in payload.team_ratings:
        upsert_team_rating(db, team_rating)
    db.flush()

    for standing in payload.standings_snapshots:
        upsert_standing_snapshot(db, standing)
    db.flush()

    for consensus in payload.external_consensus_snapshots:
        upsert_external_consensus_snapshot(db, consensus)
    db.flush()
