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
        lineups=player_payload.get("lineups", []),
        lineup_players=player_payload.get("lineup_players", []),
        team_ratings=team_rating_rows,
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
            and match["status"] == "scheduled"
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

    players: list[dict[str, object]] = []
    for source, _team_source_key, team_id in sorted(source_team_keys):
        team = teams_by_id[team_id]
        for index, position in enumerate(SQUAD_POSITIONS, start=1):
            players.append(
                {
                    "id": _player_id(team_id, index),
                    "source": source,
                    "source_id": _player_source_id(team_id, index),
                    "canonical_name": _player_name(str(team["canonical_name"]), position, index),
                    "country_code": team.get("country_code"),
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
        for index, position in enumerate(SQUAD_POSITIONS, start=1):
            player_id = _player_id(team_id, index)
            market_value = _projected_market_value(rating, position, index)
            memberships.append(
                {
                    "id": stable_entity_id("membership", team_id, player_id, readable=player_id),
                    "source": source,
                    "team_source_id": team_source_key,
                    "player_source_id": _player_source_id(team_id, index),
                    "valid_from": "2024-01-01T00:00:00+00:00",
                    "valid_to": None,
                    "as_of_date": "2026-05-25T00:00:00+00:00",
                    "squad_status": "active",
                    "shirt_number": index,
                }
            )
            player_values.append(
                {
                    "id": stable_entity_id(
                        "player_value",
                        team_id,
                        player_id,
                        PROJECTED_VALUE_AS_OF.isoformat(),
                        readable=player_id,
                    ),
                    "source": source,
                    "team_source_id": team_source_key,
                    "player_source_id": _player_source_id(team_id, index),
                    "as_of_date": PROJECTED_VALUE_AS_OF.isoformat(),
                    "market_value": market_value,
                    "currency": "EUR",
                }
            )
            player_ratings.extend(
                _player_rating_payloads(
                    source=source,
                    team_source_key=team_source_key,
                    team_id=team_id,
                    player_id=player_id,
                    player_source_id=_player_source_id(team_id, index),
                    position=position,
                    roster_index=index,
                    team_rating=rating,
                    market_value=market_value,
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
        selected_players = _selected_players_for_match(team_id, str(match["match_id"]), formation)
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
            player_id = _player_id(team_id, index)
            stat_payload = {
                "id": stable_entity_id(
                    "player_stat",
                    str(match["match_id"]),
                    team_id,
                    player_id,
                    readable=player_id,
                ),
                "source": source,
                "match_source_id": _payload_source_match_id(match),
                "team_source_id": team_source_key,
                "player_source_id": _player_source_id(team_id, index),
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
                            player_id,
                            readable=player_id,
                        ),
                        "source": source,
                        "lineup_id": lineup_id,
                        "team_source_id": team_source_key,
                        "player_source_id": _player_source_id(team_id, index),
                        "is_starter": True,
                        "position": assigned_position,
                        "position_group": position_group_for(assigned_position),
                        "sort_order": sort_order,
                        "minutes": minutes,
                    }
                )

    return {
        "players": players,
        "team_memberships": memberships,
        "player_values": player_values,
        "player_ratings": player_ratings,
        "player_match_stats": player_match_stats,
        "lineups": lineups,
        "lineup_players": lineup_players,
    }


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


def _player_source_id(team_id: str, index: int) -> str:
    return f"{team_id}_p{index:02d}"


def _player_name(team_name: str, position: str, index: int) -> str:
    return f"{team_name} {position} {index:02d}"


def _projected_market_value(rating: float, position: str, index: int) -> float:
    rating_component = max(0.35, 1.0 + (rating - 1500.0) / 850.0)
    depth_component = 1.0 - min(0.42, (index - 1) * 0.018)
    position_component = POSITION_VALUE_MULTIPLIERS[position_group_for(position)]
    return round(8_000_000.0 * rating_component * depth_component * position_component, 2)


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
) -> list[dict[str, object]]:
    value_index = min(100.0, max(1.0, market_value / 300_000.0))
    starter_likelihood = max(0.05, min(0.92, 1.0 - (roster_index - 1) * 0.04))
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
                "source": "stage7 deterministic projection",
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
) -> list[tuple[int, str, int, bool]]:
    used: set[int] = set()
    selected: list[tuple[int, str, int, bool]] = []
    for slot in FORMATION_SLOTS[formation]:
        candidates = [
            index
            for index, position in enumerate(SQUAD_POSITIONS, start=1)
            if index not in used and position_group_for(position) in SLOT_ELIGIBILITY[slot]
        ]
        candidates.sort(key=lambda index: stable_hash(team_id, match_id, slot, index))
        choice = candidates[0]
        used.add(choice)
        selected.append((choice, slot, 90, True))

    substitutes = [index for index in range(1, len(SQUAD_POSITIONS) + 1) if index not in used]
    substitutes.sort(key=lambda index: stable_hash(team_id, match_id, "sub", index))
    for substitute in substitutes[:5]:
        selected.append((substitute, SQUAD_POSITIONS[substitute - 1], 18, False))
    return selected


def _parse_datetime(value: object) -> datetime:
    if isinstance(value, datetime):
        return _ensure_utc(value)
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
