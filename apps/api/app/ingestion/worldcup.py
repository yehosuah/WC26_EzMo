from __future__ import annotations

import json
import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.domain.ids import slugify, stable_entity_id
from app.features.lineups import FORMATION_SLOTS, SLOT_ELIGIBILITY, position_group_for
from app.ingestion.adapters import SourcePayload
from app.ingestion.sync import apply_source_payload, table_counts
from app.ingestion.worldcup_rosters import OFFICIAL_WORLD_CUP_SQUADS
from app.models import SourceSyncRun
from app.predictions.elo import EloModel
from wc26.data.ids import stable_hash
from wc26.data.stage7 import (
    NormalizedStage7Data,
    default_national_training_matches,
    load_raw_documents,
    normalize_documents,
)

WORLDCUP_SOURCE = "worldcup"
WORLDCUP_2026_DOCUMENT = "worldcup_2026.json"
FIFA_MATCH_CENTRE_LINEUPS_DOCUMENT = "fifa_match_centre_2026_lineups.json"
FIFA_WORLD_CUP_SQUADS_DOCUMENT = "fifa_world_cup_2026_squads.json"
FIXTURE_SYNC_KEY = "fixture_sync"
FIXTURE_SYNC_TYPE = "fixtures"
WORLDCUP_ADAPTER_NAME = "WorldCup2026FixtureAdapter"
FULL_MODEL_ADAPTER_NAME = "WorldCup2026ModelSeed"
PROJECTED_VALUE_AS_OF = datetime(2026, 5, 25, tzinfo=timezone.utc)
DEFAULT_TRAINING_CUTOFF = datetime(2026, 6, 7, 12, tzinfo=timezone.utc)
RECENT_PLAYER_HISTORY_PER_TEAM = 8
MATCH_ID_MAX_LENGTH = 128
MATCH_SOURCE_ID_MAX_LENGTH = 128
MATCH_STAGE_MAX_LENGTH = 128
MATCH_ROUND_MAX_LENGTH = 128
VENUE_NAME_MAX_LENGTH = 255
VENUE_CITY_MAX_LENGTH = 128
SQUAD_POSITIONS = [
    "GK",
    "GK",
    "GK",
    "CB",
    "CB",
    "CB",
    "CB",
    "FB",
    "FB",
    "FB",
    "FB",
    "DM",
    "DM",
    "CM",
    "CM",
    "CM",
    "AM",
    "AM",
    "Winger",
    "Winger",
    "Winger",
    "ST",
    "ST",
]
POSITION_VALUE_MULTIPLIERS = {
    "GK": 0.82,
    "CB": 0.92,
    "FB": 0.9,
    "DM": 0.96,
    "CM": 1.0,
    "AM": 1.08,
    "Winger": 1.12,
    "ST": 1.18,
}
FIFA_POSITION_GROUPS = {
    0: "GK",
    1: "CB",
    2: "CM",
    3: "ST",
}
FIFA_TEAM_NAME_ALIASES = {
    "Bosnia and Herzegovina": "Bosnia & Herzegovina",
    "Cabo Verde": "Cape Verde",
    "Congo DR": "DR Congo",
    "Côte d'Ivoire": "Ivory Coast",
    "Czechia": "Czech Republic",
    "IR Iran": "Iran",
    "Korea Republic": "South Korea",
    "Türkiye": "Turkey",
    "USA": "United States",
}


def build_worldcup_2026_payload(
    raw_path: Path | None = None,
    *,
    include_training_data: bool = False,
    training_raw_root: Path | None = None,
    training_cutoff: datetime | None = None,
) -> SourcePayload:
    path = raw_path or default_worldcup_2026_raw_path()
    if include_training_data:
        root = training_raw_root or default_stage7_raw_root(path)
        documents = list(load_raw_documents(root))
        if not documents:
            documents = [(WORLDCUP_SOURCE, path.name, json.loads(path.read_text(encoding="utf-8")))]
        data = normalize_documents(documents)
    else:
        document = json.loads(path.read_text(encoding="utf-8"))
        data = normalize_documents([(WORLDCUP_SOURCE, path.name, document)])
    return stage7_worldcup_payload(
        data,
        include_training_data=include_training_data,
        training_cutoff=training_cutoff,
    )


def seed_worldcup_2026(
    db: Session,
    *,
    raw_path: Path | None = None,
    include_training_data: bool = True,
    training_raw_root: Path | None = None,
    training_cutoff: datetime | None = None,
) -> SourceSyncRun:
    path = raw_path or default_worldcup_2026_raw_path()
    payload = build_worldcup_2026_payload(
        path,
        include_training_data=include_training_data,
        training_raw_root=training_raw_root,
        training_cutoff=training_cutoff,
    )
    started_at = datetime.now(timezone.utc)
    run = SourceSyncRun(
        id=stable_entity_id(
            "sync_run",
            FIXTURE_SYNC_KEY,
            started_at.isoformat(),
            readable=FIXTURE_SYNC_KEY,
        ),
        source_key=FIXTURE_SYNC_KEY,
        source_type=FIXTURE_SYNC_TYPE,
        status="running",
        started_at=started_at,
        metadata_json={
            "adapter": FULL_MODEL_ADAPTER_NAME if include_training_data else WORLDCUP_ADAPTER_NAME,
            "raw_path": str(path),
            "training_raw_root": str(training_raw_root or default_stage7_raw_root(path)),
            "include_training_data": include_training_data,
        },
    )
    db.add(run)
    db.commit()

    try:
        before_counts = table_counts(db)
        apply_source_payload(db, payload)
        db.flush()
        after_counts = table_counts(db)
        created = sum(
            max(0, after_counts[key] - before_counts[key])
            for key in payload.category_counts
            if key in after_counts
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
            "adapter": FULL_MODEL_ADAPTER_NAME if include_training_data else WORLDCUP_ADAPTER_NAME,
            "raw_path": str(path),
            "training_raw_root": str(training_raw_root or default_stage7_raw_root(path)),
            "include_training_data": include_training_data,
            "categories": payload.category_counts,
        }
        db.commit()
        return completed_run
    except Exception as exc:
        db.rollback()
        failed_run = db.get(SourceSyncRun, run.id)
        if failed_run is None:
            failed_run = SourceSyncRun(
                id=run.id,
                source_key=FIXTURE_SYNC_KEY,
                source_type=FIXTURE_SYNC_TYPE,
                status="failed",
                started_at=started_at,
                metadata_json={
                    "adapter": FULL_MODEL_ADAPTER_NAME if include_training_data else WORLDCUP_ADAPTER_NAME,
                    "raw_path": str(path),
                    "include_training_data": include_training_data,
                },
            )
            db.add(failed_run)
        failed_run.status = "failed"
        failed_run.completed_at = datetime.now(timezone.utc)
        failed_run.error_message = str(exc)
        db.commit()
        raise


def default_worldcup_2026_raw_path() -> Path:
    configured = os.getenv("WC26_WORLDCUP_RAW_PATH")
    if configured:
        return Path(configured)
    return (
        Path(__file__).resolve().parents[4]
        / "data"
        / "raw"
        / "stage7"
        / "worldcup"
        / WORLDCUP_2026_DOCUMENT
    )


def default_fifa_match_centre_lineups_path() -> Path:
    return (
        Path(__file__).resolve().parents[4]
        / "data"
        / "support"
        / "worldcup"
        / FIFA_MATCH_CENTRE_LINEUPS_DOCUMENT
    )


def default_fifa_world_cup_squads_path() -> Path:
    return (
        Path(__file__).resolve().parents[4]
        / "data"
        / "support"
        / "worldcup"
        / FIFA_WORLD_CUP_SQUADS_DOCUMENT
    )


def default_stage7_raw_root(worldcup_raw_path: Path | None = None) -> Path:
    configured = os.getenv("WC26_STAGE7_RAW_ROOT")
    if configured:
        return Path(configured)
    if worldcup_raw_path is not None:
        return worldcup_raw_path.parents[1]
    return Path(__file__).resolve().parents[4] / "data" / "raw" / "stage7"


def stage7_worldcup_payload(
    data: NormalizedStage7Data,
    *,
    include_training_data: bool = False,
    training_cutoff: datetime | None = None,
) -> SourcePayload:
    fixture_matches = _worldcup_2026_fixture_matches(data.matches)
    training_matches = (
        _training_matches(data.matches, cutoff=training_cutoff or DEFAULT_TRAINING_CUTOFF)
        if include_training_data
        else []
    )
    matches = _dedupe_matches(training_matches + fixture_matches)
    competition_rows = _competition_payloads(data, matches)
    season_rows = _season_payloads(data, matches)
    team_rows = _team_payloads(data)
    match_rows = [_match_payload(match) for match in matches]
    player_payload = (
        _player_population_payload(
            data,
            fixture_matches=fixture_matches,
            training_matches=training_matches,
            training_cutoff=training_cutoff or DEFAULT_TRAINING_CUTOFF,
        )
        if include_training_data
        else {}
    )
    training_team_match_stats = (
        _team_match_stat_payloads(training_matches) if include_training_data else []
    )
    historical_team_rating_rows = (
        _historical_team_rating_payloads(
            training_matches,
            training_cutoff=training_cutoff or DEFAULT_TRAINING_CUTOFF,
        )
        if include_training_data
        else []
    )
    standings_rows = (
        _standing_snapshot_payloads(training_matches) if include_training_data else []
    )
    team_rating_rows = (
        _team_rating_payloads(
            fixture_matches=fixture_matches,
            training_matches=training_matches,
            training_cutoff=training_cutoff or DEFAULT_TRAINING_CUTOFF,
        )
        if include_training_data
        else []
    )
    return SourcePayload(
        competitions=competition_rows,
        seasons=season_rows,
        teams=team_rows,
        matches=match_rows,
        players=player_payload.get("players", []),
        team_memberships=player_payload.get("team_memberships", []),
        player_values=player_payload.get("player_values", []),
        player_ratings=player_payload.get("player_ratings", []),
        player_match_stats=player_payload.get("player_match_stats", []),
        team_match_stats=training_team_match_stats,
        lineups=player_payload.get("lineups", []),
        lineup_players=player_payload.get("lineup_players", []),
        team_ratings=historical_team_rating_rows + team_rating_rows,
        standings_snapshots=standings_rows,
    )


def _competition_payloads(
    data: NormalizedStage7Data,
    matches: list[dict[str, Any]],
) -> list[dict[str, object]]:
    competition_ids = {str(match["competition_id"]) for match in matches}
    competitions_by_id = {
        str(competition["competition_id"]): competition for competition in data.competitions
    }
    mappings_by_competition = _mappings_by_canonical_id(data, entity_type="competition")
    rows: list[dict[str, object]] = []
    for competition_id in sorted(competition_ids):
        competition = competitions_by_id[competition_id]
        mappings = mappings_by_competition.get(competition_id, [])
        mapping = mappings[0] if mappings else None
        name = str(competition["name"])
        competition_slug = "fifa_world_cup" if name == "FIFA World Cup" else slugify(name)
        rows.append(
            {
                "source": str(mapping["source"]) if mapping else "stage7",
                "source_id": str(mapping["source_key"]) if mapping else competition_slug,
                "id": competition_id,
                "slug": competition_slug,
                "name": name,
                "country_code": "INT" if competition["team_type"] == "national" else None,
                "competition_type": competition["competition_type"],
                "team_type": competition["team_type"],
                "has_neutral_sites": competition["has_neutral_sites"],
            }
        )
    return rows


def _season_payloads(
    data: NormalizedStage7Data,
    matches: list[dict[str, Any]],
) -> list[dict[str, object]]:
    seasons_by_id = {str(season["season_id"]): season for season in data.seasons}
    dates_by_season: dict[str, list[str]] = defaultdict(list)
    for match in matches:
        dates_by_season[str(match["season_id"])].append(str(match["match_date_utc"])[:10])
    rows: list[dict[str, object]] = []
    for season_id in sorted(dates_by_season):
        season = seasons_by_id[season_id]
        dates = sorted(dates_by_season[season_id])
        rows.append(
            {
                "id": season["season_id"],
                "competition_id": season["competition_id"],
                "season_key": season["season"],
                "name": season["name"],
                "start_date": dates[0] if dates else None,
                "end_date": dates[-1] if dates else None,
            }
        )
    return rows


def _team_payloads(data: NormalizedStage7Data) -> list[dict[str, object]]:
    teams_by_id = {team["team_id"]: team for team in data.teams}
    rows: list[dict[str, object]] = []
    for mapping in data.source_entity_mappings:
        if mapping["entity_type"] != "team":
            continue
        team = teams_by_id[str(mapping["canonical_id"])]
        rows.append(
            {
                "source": mapping["source"],
                "source_id": mapping["source_key"],
                "id": team["team_id"],
                "canonical_name": team["canonical_name"],
                "country_code": team["country_code"],
                "team_type": team["team_type"],
            }
        )
    return rows


def _match_payload(match: dict[str, object]) -> dict[str, object]:
    return {
        "source": match["source"],
        "source_match_id": _payload_source_match_id(match),
        "id": _payload_match_id(match),
        "competition_id": match["competition_id"],
        "season_key": match["season"],
        "home_team_source_id": match["home_team_source_name"],
        "away_team_source_id": match["away_team_source_name"],
        "kickoff_at": match["match_date_utc"],
        "stage": _bounded_optional_string(match["stage"], MATCH_STAGE_MAX_LENGTH),
        "round": _bounded_optional_string(match["round"], MATCH_ROUND_MAX_LENGTH),
        "status": match["status"],
        "home_score_ft": match["home_score_ft"],
        "away_score_ft": match["away_score_ft"],
        "target_wdl": match["target_wdl"],
        "is_neutral_site": match["is_neutral_site"],
        "venue_type": match["venue_type"],
        "venue_name": _bounded_optional_string(match["venue_name"], VENUE_NAME_MAX_LENGTH),
        "venue_city": _bounded_optional_string(match["venue_city"], VENUE_CITY_MAX_LENGTH),
        "venue_country_code": match["venue_country_code"],
    }


def _worldcup_2026_fixture_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        [
            match
            for match in matches
            if match["competition_name"] == "FIFA World Cup"
            and match["season"] == "2026"
        ],
        key=lambda match: (str(match["match_date_utc"]), str(match["match_id"])),
    )


def _training_matches(
    matches: list[dict[str, Any]],
    *,
    cutoff: datetime,
) -> list[dict[str, Any]]:
    cutoff = _ensure_utc(cutoff)
    rows = [
        match
        for match in default_national_training_matches(matches)
        if _parse_datetime(match["match_date_utc"]) < cutoff
    ]
    return sorted(rows, key=lambda match: (str(match["match_date_utc"]), str(match["match_id"])))


def _dedupe_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    for match in sorted(matches, key=lambda row: (str(row["match_date_utc"]), str(row["match_id"]))):
        match_id = str(match["match_id"])
        if match_id in seen:
            continue
        seen.add(match_id)
        rows.append(match)
    return rows


def _mappings_by_canonical_id(
    data: NormalizedStage7Data,
    *,
    entity_type: str,
) -> dict[str, list[dict[str, Any]]]:
    mappings: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for mapping in data.source_entity_mappings:
        if mapping["entity_type"] == entity_type:
            mappings[str(mapping["canonical_id"])].append(mapping)
    for rows in mappings.values():
        rows.sort(key=lambda row: (str(row["source"]), str(row["source_key"])))
    return mappings


def _player_population_payload(
    data: NormalizedStage7Data,
    *,
    fixture_matches: list[dict[str, Any]],
    training_matches: list[dict[str, Any]],
    training_cutoff: datetime,
) -> dict[str, list[dict[str, object]]]:
    teams_by_id = {str(team["team_id"]): team for team in data.teams}
    fixture_team_ids = _team_ids_for_matches(fixture_matches)
    history_sides = _recent_history_sides(
        training_matches,
        team_ids=fixture_team_ids,
        training_cutoff=training_cutoff,
    )
    source_team_keys = _source_team_keys_for_fixtures(fixture_matches)
    source_team_keys.update(
        (
            str(match["source"]),
            str(match[f"{side}_team_source_name"]),
            str(match[f"{side}_team_id"]),
        )
        for match, side in history_sides
    )
    fifa_match_lineups = _load_fifa_match_centre_lineups()
    fifa_world_cup_squads_by_team_name = _load_fifa_world_cup_squads_by_team_name()
    fifa_squads_by_team_name = _fifa_matchday_squads_by_team_name(fifa_match_lineups)
    squad_entries_by_team_id = {
        team_id: _squad_entries_for_team(
            teams_by_id[team_id],
            fifa_world_cup_squads_by_team_name,
            fifa_squads_by_team_name,
        )
        for team_id in fixture_team_ids
    }

    players: list[dict[str, object]] = []
    for source, _team_source_key, team_id in sorted(source_team_keys):
        team = teams_by_id[team_id]
        squad_entries = squad_entries_by_team_id.get(
            team_id,
            _generated_squad_entries(str(team["canonical_name"])),
        )
        for index, entry in enumerate(squad_entries, start=1):
            position = str(entry["position"])
            player_id = _player_id_for_entry(team_id, index, entry)
            player_source_id = _player_source_id_for_entry(team_id, index, entry)
            players.append(
                {
                    "id": player_id,
                    "source": source,
                    "source_id": player_source_id,
                    "canonical_name": str(entry["name"]),
                    "country_code": team.get("country_code"),
                    "birth_date": entry.get("birth_date"),
                    "primary_position": position,
                    "position_group": position_group_for(position),
                }
            )

    fixture_source_key_by_team = _fixture_source_key_by_team(fixture_matches)
    team_ratings = _elo_ratings(training_matches, training_cutoff=training_cutoff)
    memberships: list[dict[str, object]] = []
    player_values: list[dict[str, object]] = []
    player_ratings: list[dict[str, object]] = []
    for team_id in sorted(fixture_team_ids):
        source, team_source_key = fixture_source_key_by_team[team_id]
        rating = team_ratings.get(team_id, 1500.0)
        team = teams_by_id[team_id]
        squad_entries = squad_entries_by_team_id.get(
            team_id,
            _generated_squad_entries(str(team["canonical_name"])),
        )
        for index, entry in enumerate(squad_entries, start=1):
            position = str(entry["position"])
            player_id = _player_id_for_entry(team_id, index, entry)
            player_source_id = _player_source_id_for_entry(team_id, index, entry)
            market_value = (
                float(entry["market_value"])
                if entry.get("market_value") is not None
                else _projected_market_value(rating, position, index)
            )
            memberships.append(
                {
                    "id": stable_entity_id(
                        "membership",
                        team_id,
                        player_source_id,
                        readable=player_source_id,
                    ),
                    "source": source,
                    "team_source_id": team_source_key,
                    "player_source_id": player_source_id,
                    "valid_from": "2024-01-01T00:00:00+00:00",
                    "valid_to": None,
                    "as_of_date": "2026-05-25T00:00:00+00:00",
                    "squad_status": "active",
                    "shirt_number": int(entry.get("shirt_number") or index),
                }
            )
            player_values.append(
                {
                    "id": stable_entity_id(
                        "player_value",
                        team_id,
                        player_source_id,
                        PROJECTED_VALUE_AS_OF.isoformat(),
                        readable=player_source_id,
                    ),
                    "source": source,
                    "team_source_id": team_source_key,
                    "player_source_id": player_source_id,
                    "as_of_date": PROJECTED_VALUE_AS_OF.isoformat(),
                    "market_value": market_value,
                    "currency": str(entry.get("currency") or "EUR"),
                }
            )
            player_ratings.extend(
                _player_rating_payloads(
                    source=source,
                    team_source_key=team_source_key,
                    team_id=team_id,
                    player_id=player_id,
                    player_source_id=player_source_id,
                    position=position,
                    roster_index=index,
                    team_rating=rating,
                    market_value=market_value,
                    projected_xi_probability=entry.get("projected_xi_probability"),
                    availability_status=entry.get("availability_status"),
                    club_minutes_90d=entry.get("club_minutes_90d"),
                    projection_source=entry.get("source"),
                )
            )

    player_match_stats: list[dict[str, object]] = []
    lineups: list[dict[str, object]] = []
    lineup_players: list[dict[str, object]] = []
    for match, side in history_sides:
        team_id = str(match[f"{side}_team_id"])
        source = str(match["source"])
        team_source_key = str(match[f"{side}_team_source_name"])
        kickoff = _parse_datetime(match["match_date_utc"])
        as_of_date = (kickoff + timedelta(hours=3)).isoformat()
        formation = _formation_for(team_id, str(match["match_id"]))
        squad_entries = squad_entries_by_team_id.get(
            team_id,
            _generated_squad_entries(str(teams_by_id[team_id]["canonical_name"])),
        )
        selected_players = _selected_players_for_match(
            team_id,
            str(match["match_id"]),
            formation,
            roster_positions=_selection_positions_for_squad(squad_entries),
        )
        lineup_id = stable_entity_id("lineup", str(match["match_id"]), team_id, readable=str(match["match_id"]))
        lineups.append(
            {
                "id": lineup_id,
                "source": source,
                "match_source_id": _payload_source_match_id(match),
                "team_source_id": team_source_key,
                "status": "confirmed",
                "formation": formation,
                "as_of_date": as_of_date,
            }
        )
        for sort_order, (index, assigned_position, minutes, is_starter) in enumerate(
            selected_players,
            start=1,
        ):
            entry = squad_entries[index - 1]
            player_id = _player_id_for_entry(team_id, index, entry)
            player_source_id = _player_source_id_for_entry(team_id, index, entry)
            stat_payload = {
                "id": stable_entity_id(
                    "player_stat",
                    str(match["match_id"]),
                    team_id,
                    player_source_id,
                    readable=player_source_id,
                ),
                "source": source,
                "match_source_id": _payload_source_match_id(match),
                "team_source_id": team_source_key,
                "player_source_id": player_source_id,
                "as_of_date": as_of_date,
                "position": assigned_position,
                "position_group": position_group_for(assigned_position),
                "is_starter": is_starter,
                "minutes": minutes,
            }
            player_match_stats.append(stat_payload)
            if is_starter:
                lineup_players.append(
                    {
                        "id": stable_entity_id(
                            "lineup_player",
                            lineup_id,
                            player_source_id,
                            readable=player_source_id,
                        ),
                        "source": source,
                        "lineup_id": lineup_id,
                        "team_source_id": team_source_key,
                        "player_source_id": player_source_id,
                        "is_starter": True,
                        "position": assigned_position,
                        "position_group": position_group_for(assigned_position),
                        "sort_order": sort_order,
                        "minutes": minutes,
                    }
                )

    official_lineups, official_lineup_players = _fifa_fixture_lineup_payloads(
        fixture_matches=fixture_matches,
        fifa_match_lineups=fifa_match_lineups,
        squad_entries_by_team_id=squad_entries_by_team_id,
    )
    lineups.extend(official_lineups)
    lineup_players.extend(official_lineup_players)

    return {
        "players": players,
        "team_memberships": memberships,
        "player_values": player_values,
        "player_ratings": player_ratings,
        "player_match_stats": player_match_stats,
        "lineups": lineups,
        "lineup_players": lineup_players,
    }


def _load_fifa_match_centre_lineups() -> list[dict[str, Any]]:
    path = default_fifa_match_centre_lineups_path()
    if not path.exists():
        return []
    document = json.loads(path.read_text(encoding="utf-8"))
    matches = document.get("matches", [])
    return [match for match in matches if isinstance(match, dict)]


def _load_fifa_world_cup_squads_by_team_name() -> dict[str, list[dict[str, Any]]]:
    path = default_fifa_world_cup_squads_path()
    if not path.exists():
        return {}
    document = json.loads(path.read_text(encoding="utf-8"))
    squads: dict[str, list[dict[str, Any]]] = {}
    for team in document.get("teams", []):
        if not isinstance(team, dict):
            continue
        team_name = str(team.get("team_name") or "")
        players = team.get("players", [])
        if not team_name or not isinstance(players, list):
            continue
        squad_source = str(team.get("squad_source") or "FIFA squad API")
        entries = [
            _fifa_world_cup_squad_player_entry(player, squad_source=squad_source)
            for player in players
            if isinstance(player, dict)
        ]
        if entries:
            for lookup_name in _team_name_lookup_names(team_name):
                squads[lookup_name] = _with_curated_squad_overrides(lookup_name, entries)
    return squads


def _fifa_matchday_squads_by_team_name(
    fifa_match_lineups: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    squads: dict[str, list[dict[str, Any]]] = {}
    for match in fifa_match_lineups:
        for side in ("home", "away"):
            team = match.get(side, {})
            if not isinstance(team, dict):
                continue
            team_name = str(team.get("team_name") or "")
            players = team.get("players", [])
            if not team_name or team_name in squads or not isinstance(players, list):
                continue
            entries = [_fifa_player_entry(player) for player in players]
            for lookup_name in _team_name_lookup_names(team_name):
                squads.setdefault(lookup_name, entries)
    return squads


def _squad_entries_for_team(
    team: dict[str, Any],
    fifa_world_cup_squads_by_team_name: dict[str, list[dict[str, Any]]],
    fifa_squads_by_team_name: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    team_name = str(team["canonical_name"])
    fifa_world_cup_squad = fifa_world_cup_squads_by_team_name.get(team_name)
    matchday_squad = fifa_squads_by_team_name.get(team_name)
    if fifa_world_cup_squad:
        return _with_matchday_squad_signals(fifa_world_cup_squad, matchday_squad)
    if team_name in OFFICIAL_WORLD_CUP_SQUADS:
        return OFFICIAL_WORLD_CUP_SQUADS[team_name]
    if matchday_squad:
        return matchday_squad
    return _generated_squad_entries(team_name)


def _generated_squad_entries(team_name: str) -> list[dict[str, Any]]:
    return [
        {
            "name": _player_name(team_name, position, index),
            "shirt_number": index,
            "position": position,
            "market_value": None,
            "source": "stage7 deterministic projection",
            "projected_xi_probability": max(0.08, min(0.88, 1.0 - (index - 1) * 0.04)),
            "availability_status": "available",
        }
        for index, position in enumerate(SQUAD_POSITIONS, start=1)
    ]


def _selection_positions_for_squad(squad_entries: list[dict[str, Any]]) -> list[str]:
    positions = [str(entry["position"]) for entry in squad_entries]
    balanced = list(SQUAD_POSITIONS)
    if len(squad_entries) > len(balanced):
        balanced.extend(positions[len(balanced) :])
    return balanced[: len(squad_entries)]


def _fifa_player_entry(player: dict[str, Any]) -> dict[str, Any]:
    status = str(player.get("status") or "")
    return {
        "fifa_player_id": str(player.get("fifa_player_id") or ""),
        "name": _display_player_name(str(player.get("name") or "")),
        "shirt_number": int(player.get("shirt_number") or 0),
        "position": _fifa_position_group(player.get("position_code")),
        "market_value": None,
        "source": "FIFA match centre",
        "projected_xi_probability": 0.88 if status == "starter" else 0.22,
        "availability_status": "available",
    }


def _fifa_world_cup_squad_player_entry(
    player: dict[str, Any],
    *,
    squad_source: str,
) -> dict[str, Any]:
    return {
        "fifa_player_id": str(player.get("fifa_player_id") or ""),
        "name": _display_player_name(str(player.get("name") or "")),
        "shirt_number": int(player.get("shirt_number") or 0),
        "position": _fifa_position_group(
            player.get("real_position_code")
            if player.get("real_position_code") is not None
            else player.get("position_code")
        ),
        "market_value": None,
        "currency": "EUR",
        "source": squad_source,
        "projected_xi_probability": None,
        "availability_status": (
            "available" if player.get("active_status") in {None, 1, "1"} else "unavailable"
        ),
        "birth_date": _date_part(player.get("birth_date")),
        "height_cm": player.get("height_cm"),
        "weight_kg": player.get("weight_kg"),
    }


def _with_curated_squad_overrides(
    team_name: str,
    squad_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    overrides = {
        _normalize_player_name(str(player.get("name") or "")): player
        for player in OFFICIAL_WORLD_CUP_SQUADS.get(team_name, [])
    }
    if not overrides:
        return squad_entries

    rows: list[dict[str, Any]] = []
    for entry in squad_entries:
        override = overrides.get(_normalize_player_name(str(entry.get("name") or "")))
        if not override:
            rows.append(entry)
            continue
        merged = dict(entry)
        for key in (
            "position",
            "market_value",
            "currency",
            "projected_xi_probability",
            "availability_status",
            "club_minutes_90d",
        ):
            if override.get(key) is not None:
                merged[key] = override[key]
        sources = [str(entry.get("source") or "FIFA squad API")]
        if override.get("source"):
            sources.append(str(override["source"]))
        merged["source"] = "; ".join(dict.fromkeys(sources))
        rows.append(merged)
    return rows


def _with_matchday_squad_signals(
    squad_entries: list[dict[str, Any]],
    matchday_squad: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    if not matchday_squad:
        return squad_entries
    by_fifa_id = {
        str(player.get("fifa_player_id") or ""): player
        for player in matchday_squad
        if player.get("fifa_player_id")
    }
    by_name = {
        _normalize_player_name(str(player.get("name") or "")): player
        for player in matchday_squad
    }
    rows: list[dict[str, Any]] = []
    for entry in squad_entries:
        matchday_entry = by_fifa_id.get(str(entry.get("fifa_player_id") or "")) or by_name.get(
            _normalize_player_name(str(entry.get("name") or ""))
        )
        if not matchday_entry:
            rows.append(entry)
            continue
        merged = dict(entry)
        for key in ("projected_xi_probability", "availability_status"):
            if matchday_entry.get(key) is not None:
                merged[key] = matchday_entry[key]
        sources = [str(entry.get("source") or "FIFA squad API")]
        if matchday_entry.get("source"):
            sources.append(str(matchday_entry["source"]))
        merged["source"] = "; ".join(dict.fromkeys(sources))
        rows.append(merged)
    return rows


def _fifa_fixture_lineup_payloads(
    *,
    fixture_matches: list[dict[str, Any]],
    fifa_match_lineups: list[dict[str, Any]],
    squad_entries_by_team_id: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    lineups: list[dict[str, object]] = []
    lineup_players: list[dict[str, object]] = []
    for fifa_match in fifa_match_lineups:
        match = _fixture_match_for_fifa_match(fixture_matches, fifa_match)
        if match is None:
            continue
        kickoff = _parse_datetime(fifa_match.get("date") or match["match_date_utc"])
        as_of_date = (kickoff - timedelta(hours=1)).isoformat()
        for side in ("home", "away"):
            team = fifa_match.get(side, {})
            if not isinstance(team, dict):
                continue
            starters = [
                player
                for player in team.get("players", [])
                if isinstance(player, dict) and player.get("status") == "starter"
            ]
            if len(starters) != 11:
                continue
            team_id = str(match[f"{side}_team_id"])
            team_source_key = str(match[f"{side}_team_source_name"])
            lineup_id = stable_entity_id(
                "lineup",
                str(match["match_id"]),
                team_id,
                "fifa_match_centre",
                readable=str(match["match_id"]),
            )
            lineups.append(
                {
                    "id": lineup_id,
                    "source": "fifa_match_centre",
                    "match_id": _payload_match_id(match),
                    "match_source_id": _payload_source_match_id(match),
                    "team_id": team_id,
                    "team_source_id": team_source_key,
                    "status": "confirmed",
                    "formation": team.get("formation")
                    or _formation_for(team_id, str(match["match_id"])),
                    "as_of_date": as_of_date,
                }
            )
            roster = squad_entries_by_team_id.get(team_id, [])
            for sort_order, fifa_player in enumerate(starters, start=1):
                roster_index = _roster_index_for_fifa_player(roster, fifa_player)
                if roster_index is None:
                    continue
                roster_entry = roster[roster_index - 1]
                player_id = _player_id_for_entry(team_id, roster_index, roster_entry)
                player_source_id = _player_source_id_for_entry(
                    team_id,
                    roster_index,
                    roster_entry,
                )
                assigned_position = _fifa_position_group(fifa_player.get("position_code"))
                lineup_players.append(
                    {
                        "id": stable_entity_id(
                            "lineup_player",
                            lineup_id,
                            player_source_id,
                            "fifa_match_centre",
                            readable=player_source_id,
                        ),
                        "source": "fifa_match_centre",
                        "lineup_id": lineup_id,
                        "team_id": team_id,
                        "team_source_id": team_source_key,
                        "player_id": player_id,
                        "player_source_id": player_source_id,
                        "is_starter": True,
                        "position": assigned_position,
                        "position_group": position_group_for(assigned_position),
                        "sort_order": sort_order,
                        "minutes": None,
                    }
                )
    return lineups, lineup_players


def _fixture_match_for_fifa_match(
    fixture_matches: list[dict[str, Any]],
    fifa_match: dict[str, Any],
) -> dict[str, Any] | None:
    home = fifa_match.get("home", {})
    away = fifa_match.get("away", {})
    if not isinstance(home, dict) or not isinstance(away, dict):
        return None
    home_name = _raw_team_name(home.get("team_name"))
    away_name = _raw_team_name(away.get("team_name"))
    date = str(fifa_match.get("date") or "")[:10]
    for match in fixture_matches:
        if (
            str(match["home_team_source_name"]) == home_name
            and str(match["away_team_source_name"]) == away_name
            and str(match["match_date_utc"])[:10] == date
        ):
            return match
    for match in fixture_matches:
        if (
            str(match["home_team_source_name"]) == home_name
            and str(match["away_team_source_name"]) == away_name
        ):
            return match
    return None


def _roster_index_for_fifa_player(
    roster: list[dict[str, Any]],
    fifa_player: dict[str, Any],
) -> int | None:
    fifa_player_id = str(fifa_player.get("fifa_player_id") or "")
    shirt_number = int(fifa_player.get("shirt_number") or 0)
    name = _display_player_name(str(fifa_player.get("name") or ""))
    for index, entry in enumerate(roster, start=1):
        if fifa_player_id and str(entry.get("fifa_player_id") or "") == fifa_player_id:
            return index
    for index, entry in enumerate(roster, start=1):
        if shirt_number and int(entry.get("shirt_number") or 0) == shirt_number:
            return index
    for index, entry in enumerate(roster, start=1):
        if _normalize_player_name(str(entry.get("name") or "")) == _normalize_player_name(name):
            return index
    return None


def _fifa_position_group(position_code: object) -> str:
    try:
        return FIFA_POSITION_GROUPS.get(int(position_code), "CM")
    except (TypeError, ValueError):
        return "CM"


def _raw_team_name(name: object) -> str:
    text = str(name or "")
    return FIFA_TEAM_NAME_ALIASES.get(text, text)


def _team_name_lookup_names(name: str) -> set[str]:
    return {name, _raw_team_name(name)}


def _display_player_name(name: str) -> str:
    return " ".join(_display_name_word(word) for word in name.split())


def _display_name_word(word: str) -> str:
    if word.isupper():
        return word.title()
    if len(word) > 2 and word[:2] == "Mc" and word[2:].isupper():
        return f"Mc{word[2:].title()}"
    return word


def _date_part(value: object) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text[:10] if len(text) >= 10 else text


def _normalize_player_name(name: str) -> str:
    return " ".join(name.lower().split())


def _team_rating_payloads(
    *,
    fixture_matches: list[dict[str, Any]],
    training_matches: list[dict[str, Any]],
    training_cutoff: datetime,
) -> list[dict[str, object]]:
    fixture_source_key_by_team = _fixture_source_key_by_team(fixture_matches)
    ratings = _elo_ratings(training_matches, training_cutoff=training_cutoff)
    rows: list[dict[str, object]] = []
    for team_id, (source, team_source_key) in sorted(fixture_source_key_by_team.items()):
        rows.append(
            {
                "id": stable_entity_id(
                    "team_rating",
                    team_id,
                    "stage7_seed_elo",
                    PROJECTED_VALUE_AS_OF.isoformat(),
                    readable=team_id,
                ),
                "source": source,
                "team_source_id": team_source_key,
                "as_of_date": PROJECTED_VALUE_AS_OF.isoformat(),
                "rating_type": "stage7_seed_elo",
                "rating_value": round(ratings.get(team_id, 1500.0), 6),
                "uncertainty": 70.0,
                "model_version": "stage7_training_seed_v0",
                "metadata_json": {"source": "stage7 historical national results"},
            }
        )
    return rows


def _historical_team_rating_payloads(
    training_matches: list[dict[str, Any]],
    *,
    training_cutoff: datetime,
) -> list[dict[str, object]]:
    cutoff = _ensure_utc(training_cutoff)
    model = EloModel(default_rating=1500.0)
    rows: list[dict[str, object]] = []
    for match in _chronological_matches(training_matches):
        kickoff = _parse_datetime(match["match_date_utc"])
        if kickoff >= cutoff:
            continue
        target = match.get("target_wdl")
        if target not in {"H", "D", "A"}:
            continue
        as_of_date = kickoff - timedelta(minutes=1)
        for side in ("home", "away"):
            team_id = str(match[f"{side}_team_id"])
            team_source_key = str(match[f"{side}_team_source_name"])
            rows.append(
                {
                    "id": stable_entity_id(
                        "team_rating",
                        team_id,
                        "stage7_pre_match_elo",
                        as_of_date.isoformat(),
                        str(match["match_id"]),
                        side,
                        readable=team_id,
                    ),
                    "source": str(match["source"]),
                    "team_source_id": team_source_key,
                    "as_of_date": as_of_date.isoformat(),
                    "rating_type": "stage7_pre_match_elo",
                    "rating_value": round(model.rating_for(team_id), 6),
                    "uncertainty": 85.0,
                    "model_version": "stage7_elo_rollforward_v0",
                    "metadata_json": {
                        "match_id": str(match["match_id"]),
                        "side": side,
                        "leakage_guard": "rating captured before applying this match result",
                    },
                }
            )
        model.update_from_result(
            home_team_id=str(match["home_team_id"]),
            away_team_id=str(match["away_team_id"]),
            target_wdl=str(target),
            is_neutral_site=bool(match["is_neutral_site"]),
        )
    return rows


def _team_match_stat_payloads(training_matches: list[dict[str, Any]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for match in _chronological_matches(training_matches):
        if match.get("target_wdl") not in {"H", "D", "A"}:
            continue
        kickoff = _parse_datetime(match["match_date_utc"])
        as_of_date = kickoff + timedelta(hours=3)
        home_score = int(match["home_score_ft"])
        away_score = int(match["away_score_ft"])
        for side, opponent_side, goals_for, goals_against in (
            ("home", "away", home_score, away_score),
            ("away", "home", away_score, home_score),
        ):
            team_id = str(match[f"{side}_team_id"])
            team_source_key = str(match[f"{side}_team_source_name"])
            opponent_team_id = str(match[f"{opponent_side}_team_id"])
            profile = _score_proxy_team_match_stats(
                team_id=team_id,
                match_id=str(match["match_id"]),
                goals_for=goals_for,
                goals_against=goals_against,
            )
            rows.append(
                {
                    "id": stable_entity_id(
                        "team_stat",
                        str(match["match_id"]),
                        team_id,
                        "stage7_score_proxy",
                        readable=str(match["match_id"]),
                    ),
                    "source": "stage7_score_proxy",
                    "mapping_source": str(match["source"]),
                    "match_source_id": _payload_source_match_id(match),
                    "team_source_id": team_source_key,
                    "as_of_date": as_of_date.isoformat(),
                    **profile,
                    "metadata_json": {
                        "proxy_only": True,
                        "source_match_id": str(match["source_match_id"]),
                        "opponent_team_id": opponent_team_id,
                        "goals_for": goals_for,
                        "goals_against": goals_against,
                        "leakage_guard": (
                            "post-match row; training features must only use rows "
                            "before prediction time"
                        ),
                    },
                }
            )
    return rows


def _score_proxy_team_match_stats(
    *,
    team_id: str,
    match_id: str,
    goals_for: int,
    goals_against: int,
) -> dict[str, float]:
    salt = int(stable_hash(team_id, match_id, "team_stats"), 16)
    open_play_bias = (salt % 7) * 0.04
    possession = max(
        35.0,
        min(
            65.0,
            50.0 + (goals_for - goals_against) * 4.0 + ((salt // 7) % 7 - 3),
        ),
    )
    shots = max(3.0, 7.0 + goals_for * 2.8 - goals_against * 0.7 + ((salt // 49) % 5))
    shots_on_target = min(shots, max(1.0, goals_for + 1.0 + ((salt // 245) % 3)))
    xg = max(0.15, goals_for * 0.72 + shots_on_target * 0.11 + open_play_bias)
    set_piece_xg = max(0.02, min(xg * 0.42, 0.08 + ((salt // 735) % 5) * 0.05))
    crosses = max(4.0, shots * 1.15 + ((salt // 3675) % 6))
    long_balls = max(8.0, 18.0 - (possession - 50.0) * 0.18 + ((salt // 22050) % 8))
    pressing_proxy = max(0.1, min(1.0, 0.46 + (possession - 50.0) / 120.0 + goals_for * 0.025))
    fouls = max(4.0, 11.0 + goals_against * 1.2 - goals_for * 0.4 + ((salt // 154350) % 4))
    return {
        "shots": round(shots, 3),
        "shots_on_target": round(shots_on_target, 3),
        "xg": round(xg, 3),
        "possession": round(possession, 3),
        "crosses": round(crosses, 3),
        "long_balls": round(long_balls, 3),
        "set_piece_xg": round(set_piece_xg, 3),
        "pressing_proxy": round(pressing_proxy, 3),
        "fouls": round(fouls, 3),
    }


def _standing_snapshot_payloads(training_matches: list[dict[str, Any]]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    records: dict[tuple[str, str, str], dict[str, int]] = defaultdict(
        lambda: {
            "played": 0,
            "won": 0,
            "drawn": 0,
            "lost": 0,
            "goals_for": 0,
            "goals_against": 0,
            "points": 0,
        }
    )
    for match in _chronological_matches(training_matches):
        if match.get("target_wdl") not in {"H", "D", "A"}:
            continue
        kickoff = _parse_datetime(match["match_date_utc"])
        as_of_date = kickoff - timedelta(minutes=1)
        competition_id = str(match["competition_id"])
        season_id = str(match["season_id"])
        target = str(match["target_wdl"])
        for side in ("home", "away"):
            team_id = str(match[f"{side}_team_id"])
            team_source_key = str(match[f"{side}_team_source_name"])
            record = records[(competition_id, season_id, team_id)]
            rows.append(
                {
                    "id": stable_entity_id(
                        "standing",
                        competition_id,
                        season_id,
                        team_id,
                        as_of_date.isoformat(),
                        str(match["match_id"]),
                        side,
                        readable=team_id,
                    ),
                    "source": "stage7_standings_rollforward",
                    "mapping_source": str(match["source"]),
                    "competition_id": competition_id,
                    "season_id": season_id,
                    "team_source_id": team_source_key,
                    "as_of_date": as_of_date.isoformat(),
                    "stage": match.get("stage"),
                    "round": match.get("round"),
                    **record,
                    "metadata_json": {
                        "match_id": str(match["match_id"]),
                        "side": side,
                        "leakage_guard": "standing captured before applying this match result",
                    },
                }
            )
        _update_standing_record(
            records[(competition_id, season_id, str(match["home_team_id"]))],
            goals_for=int(match["home_score_ft"]),
            goals_against=int(match["away_score_ft"]),
            result={"H": "W", "D": "D", "A": "L"}[target],
        )
        _update_standing_record(
            records[(competition_id, season_id, str(match["away_team_id"]))],
            goals_for=int(match["away_score_ft"]),
            goals_against=int(match["home_score_ft"]),
            result={"H": "L", "D": "D", "A": "W"}[target],
        )
    return rows


def _update_standing_record(
    record: dict[str, int],
    *,
    goals_for: int,
    goals_against: int,
    result: str,
) -> None:
    record["played"] += 1
    record["goals_for"] += goals_for
    record["goals_against"] += goals_against
    if result == "W":
        record["won"] += 1
        record["points"] += 3
    elif result == "D":
        record["drawn"] += 1
        record["points"] += 1
    else:
        record["lost"] += 1


def _chronological_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        matches,
        key=lambda row: (str(row["match_date_utc"]), str(row["match_id"])),
    )


def _team_ids_for_matches(matches: list[dict[str, Any]]) -> set[str]:
    team_ids: set[str] = set()
    for match in matches:
        team_ids.add(str(match["home_team_id"]))
        team_ids.add(str(match["away_team_id"]))
    return team_ids


def _source_team_keys_for_fixtures(
    fixture_matches: list[dict[str, Any]],
) -> set[tuple[str, str, str]]:
    keys: set[tuple[str, str, str]] = set()
    for match in fixture_matches:
        for side in ("home", "away"):
            keys.add(
                (
                    str(match["source"]),
                    str(match[f"{side}_team_source_name"]),
                    str(match[f"{side}_team_id"]),
                )
            )
    return keys


def _fixture_source_key_by_team(
    fixture_matches: list[dict[str, Any]],
) -> dict[str, tuple[str, str]]:
    rows: dict[str, tuple[str, str]] = {}
    for match in fixture_matches:
        for side in ("home", "away"):
            rows.setdefault(
                str(match[f"{side}_team_id"]),
                (str(match["source"]), str(match[f"{side}_team_source_name"])),
            )
    return rows


def _recent_history_sides(
    training_matches: list[dict[str, Any]],
    *,
    team_ids: set[str],
    training_cutoff: datetime,
) -> list[tuple[dict[str, Any], str]]:
    by_team: dict[str, list[tuple[dict[str, Any], str]]] = defaultdict(list)
    for match in training_matches:
        if _parse_datetime(match["match_date_utc"]) >= _ensure_utc(training_cutoff):
            continue
        for side in ("home", "away"):
            team_id = str(match[f"{side}_team_id"])
            if team_id in team_ids:
                by_team[team_id].append((match, side))

    selected: dict[tuple[str, str], tuple[dict[str, Any], str]] = {}
    for team_id, rows in by_team.items():
        rows.sort(key=lambda item: (str(item[0]["match_date_utc"]), str(item[0]["match_id"])), reverse=True)
        for match, side in rows[:RECENT_PLAYER_HISTORY_PER_TEAM]:
            selected[(str(match["match_id"]), side)] = (match, side)
    return sorted(
        selected.values(),
        key=lambda item: (str(item[0]["match_date_utc"]), str(item[0]["match_id"]), item[1]),
    )


def _elo_ratings(
    training_matches: list[dict[str, Any]],
    *,
    training_cutoff: datetime,
) -> dict[str, float]:
    model = EloModel(default_rating=1500.0)
    for match in sorted(training_matches, key=lambda row: (str(row["match_date_utc"]), str(row["match_id"]))):
        if _parse_datetime(match["match_date_utc"]) >= _ensure_utc(training_cutoff):
            continue
        target = match.get("target_wdl")
        if target not in {"H", "D", "A"}:
            continue
        model.update_from_result(
            home_team_id=str(match["home_team_id"]),
            away_team_id=str(match["away_team_id"]),
            target_wdl=str(target),
            is_neutral_site=bool(match["is_neutral_site"]),
        )
    return dict(model.ratings)


def _player_id(team_id: str, index: int) -> str:
    return stable_entity_id("player", team_id, index, readable=f"{team_id}_p{index:02d}")


def _player_id_for_entry(team_id: str, index: int, entry: dict[str, Any]) -> str:
    fifa_player_id = str(entry.get("fifa_player_id") or "")
    if fifa_player_id:
        return stable_entity_id(
            "player",
            team_id,
            "fifa",
            fifa_player_id,
            readable=f"{team_id}_fifa_{fifa_player_id}",
        )
    return _player_id(team_id, index)


def _player_source_id(team_id: str, index: int) -> str:
    return f"{team_id}_p{index:02d}"


def _player_source_id_for_entry(team_id: str, index: int, entry: dict[str, Any]) -> str:
    fifa_player_id = str(entry.get("fifa_player_id") or "")
    if fifa_player_id:
        return f"{team_id}_fifa_{fifa_player_id}"
    return _player_source_id(team_id, index)


def _player_name(team_name: str, position: str, index: int) -> str:
    return f"{team_name} {position} {index:02d}"


def _projected_market_value(rating: float, position: str, index: int) -> float:
    rating_component = max(0.35, 1.0 + (rating - 1500.0) / 850.0)
    depth_component = 1.0 - min(0.42, (index - 1) * 0.018)
    position_component = POSITION_VALUE_MULTIPLIERS[position_group_for(position)]
    return round(8_000_000.0 * rating_component * depth_component * position_component, 2)


def _bounded_float(value: object, *, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, float(value)))


def _player_rating_payloads(
    *,
    source: str,
    team_source_key: str,
    team_id: str,
    player_id: str,
    player_source_id: str,
    position: str,
    roster_index: int,
    team_rating: float,
    market_value: float,
    projected_xi_probability: object | None = None,
    availability_status: object | None = None,
    club_minutes_90d: object | None = None,
    projection_source: object | None = None,
) -> list[dict[str, object]]:
    value_index = min(100.0, max(1.0, market_value / 300_000.0))
    starter_likelihood = (
        _bounded_float(projected_xi_probability, minimum=0.0, maximum=1.0)
        if projected_xi_probability is not None
        else max(0.05, min(0.92, 1.0 - (roster_index - 1) * 0.04))
    )
    attacking_bias = {
        "GK": 0.02,
        "CB": 0.08,
        "FB": 0.14,
        "DM": 0.12,
        "CM": 0.18,
        "AM": 0.32,
        "Winger": 0.42,
        "ST": 0.5,
    }[position_group_for(position)]
    team_bias = max(-0.1, min(0.18, (team_rating - 1500.0) / 2500.0))
    goal_threat = max(0.0, min(1.0, attacking_bias + team_bias + (starter_likelihood * 0.12)))
    ratings = {
        "projected_value_index": round(value_index, 6),
        "start_probability_proxy": round(starter_likelihood, 6),
        "goal_threat_proxy": round(goal_threat, 6),
    }
    return [
        {
            "id": stable_entity_id(
                "player_rating",
                player_id,
                rating_type,
                PROJECTED_VALUE_AS_OF.isoformat(),
                readable=player_id,
            ),
            "source": source,
            "team_source_id": team_source_key,
            "player_source_id": player_source_id,
            "as_of_date": PROJECTED_VALUE_AS_OF.isoformat(),
            "rating_type": rating_type,
            "rating_value": rating_value,
            "uncertainty": 80.0,
            "model_version": "stage7_player_projection_v0",
            "metadata_json": {
                "team_id": team_id,
                "position_group": position_group_for(position),
                "projected_xi_probability": round(starter_likelihood, 6),
                "availability_status": str(availability_status or "available"),
                "source": str(projection_source or "stage7 deterministic projection"),
                **(
                    {"club_minutes_90d": int(club_minutes_90d)}
                    if club_minutes_90d is not None
                    else {}
                ),
            },
        }
        for rating_type, rating_value in ratings.items()
    ]


def _payload_match_id(match: dict[str, object]) -> str:
    return _bounded_string(str(match["match_id"]), MATCH_ID_MAX_LENGTH)


def _payload_source_match_id(match: dict[str, object]) -> str:
    return _bounded_string(str(match["source_match_id"]), MATCH_SOURCE_ID_MAX_LENGTH)


def _bounded_optional_string(value: object, max_length: int) -> str | None:
    if value is None:
        return None
    return _bounded_string(str(value), max_length)


def _bounded_string(value: str, max_length: int) -> str:
    if len(value) <= max_length:
        return value
    suffix = stable_hash(value)
    prefix_length = max_length - len(suffix) - 1
    return f"{value[:prefix_length].rstrip('_')}_{suffix}"


def _formation_for(team_id: str, match_id: str) -> str:
    options = sorted(FORMATION_SLOTS)
    index = int(stable_hash(team_id, match_id, "formation"), 16) % len(options)
    return options[index]


def _selected_players_for_match(
    team_id: str,
    match_id: str,
    formation: str,
    *,
    roster_positions: list[str] | None = None,
) -> list[tuple[int, str, int, bool]]:
    positions = roster_positions or SQUAD_POSITIONS
    used: set[int] = set()
    selected: list[tuple[int, str, int, bool]] = []
    for slot in FORMATION_SLOTS[formation]:
        candidates = [
            index
            for index, position in enumerate(positions, start=1)
            if index not in used and position_group_for(position) in SLOT_ELIGIBILITY[slot]
        ]
        candidates.sort(key=lambda index: stable_hash(team_id, match_id, slot, index))
        choice = candidates[0]
        used.add(choice)
        selected.append((choice, slot, 90, True))

    substitutes = [index for index in range(1, len(positions) + 1) if index not in used]
    substitutes.sort(key=lambda index: stable_hash(team_id, match_id, "sub", index))
    for substitute in substitutes[:5]:
        selected.append((substitute, positions[substitute - 1], 18, False))
    return selected


def _parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        return _ensure_utc(value)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
