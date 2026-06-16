from __future__ import annotations

from datetime import date, datetime
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.ids import slugify, stable_entity_id, stable_hash
from app.domain.targets import build_target_wdl
from app.features.lineups import position_group_for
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
    SourceEntityMapping,
    StandingSnapshot,
    Team,
    TeamMembership,
    TeamMatchStat,
    TeamRating,
)


def parse_date(value: Optional[str]) -> Optional[date]:
    if value is None:
        return None
    return date.fromisoformat(value)


def parse_datetime(value: object) -> datetime:
    if value is None:
        raise ValueError("datetime value cannot be None")
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def parse_optional_datetime(value: object) -> Optional[datetime]:
    if value is None:
        return None
    return parse_datetime(value)


def source_key_for_team(payload: dict[str, object]) -> str:
    if payload.get("source_id"):
        return str(payload["source_id"])
    return "|".join(
        [
            slugify(str(payload["canonical_name"])),
            str(payload.get("country_code") or ""),
            str(payload["team_type"]),
        ]
    )


def source_key_for_player(payload: dict[str, object]) -> str:
    if payload.get("source_id"):
        return str(payload["source_id"])
    return "|".join(
        [
            slugify(str(payload["canonical_name"])),
            str(payload.get("country_code") or ""),
            str(payload.get("primary_position") or ""),
        ]
    )


def source_key_for_entity(payload: dict[str, object], *fallback_parts: object) -> str:
    if payload.get("source_id"):
        return str(payload["source_id"])
    if payload.get("source_match_id"):
        return str(payload["source_match_id"])
    return stable_hash(*fallback_parts)


def upsert_mapping(
    db: Session,
    *,
    source: str,
    entity_type: str,
    source_key: str,
    source_name: str,
    canonical_id: str,
) -> SourceEntityMapping:
    mapping_id = stable_entity_id("map", source, entity_type, source_key, readable=source_key)
    mapping = db.get(SourceEntityMapping, mapping_id)
    if mapping is None:
        mapping = SourceEntityMapping(
            id=mapping_id,
            source=source,
            entity_type=entity_type,
            source_key=source_key,
            source_name=source_name,
            canonical_id=canonical_id,
        )
        db.add(mapping)
    else:
        mapping.source_name = source_name
        mapping.canonical_id = canonical_id
    return mapping


def upsert_competition(db: Session, payload: dict[str, object]) -> Competition:
    slug = str(payload.get("slug") or slugify(str(payload["name"])))
    competition_id = str(
        payload.get("id")
        or stable_entity_id("comp", slug, payload.get("country_code"), readable=slug)
    )
    competition = db.get(Competition, competition_id)
    if competition is None:
        competition = Competition(id=competition_id, slug=slug)
        db.add(competition)

    competition.name = str(payload["name"])
    competition.country_code = payload.get("country_code") and str(payload["country_code"])
    competition.competition_type = str(payload["competition_type"])
    competition.team_type = str(payload["team_type"])
    competition.has_neutral_sites = bool(payload.get("has_neutral_sites", False))

    upsert_mapping(
        db,
        source=str(payload["source"]),
        entity_type="competition",
        source_key=source_key_for_entity(payload, slug),
        source_name=competition.name,
        canonical_id=competition.id,
    )
    return competition


def upsert_season(db: Session, payload: dict[str, object]) -> Season:
    competition_id = str(payload["competition_id"])
    season_key = str(payload["season_key"])
    season_id = str(
        payload.get("id") or stable_entity_id("season", competition_id, season_key, readable=season_key)
    )
    season = db.get(Season, season_id)
    if season is None:
        season = Season(id=season_id, competition_id=competition_id, season_key=season_key)
        db.add(season)

    season.name = str(payload.get("name") or season_key)
    season.start_date = parse_date(payload.get("start_date") and str(payload["start_date"]))
    season.end_date = parse_date(payload.get("end_date") and str(payload["end_date"]))
    return season


def upsert_team(db: Session, payload: dict[str, object]) -> Team:
    source_key = source_key_for_team(payload)
    canonical_name = str(payload["canonical_name"])
    slug = slugify(canonical_name)
    team_type = str(payload["team_type"])
    country_code = payload.get("country_code") and str(payload["country_code"])
    team_id = str(
        payload.get("id")
        or stable_entity_id("team", canonical_name, country_code, team_type, readable=canonical_name)
    )

    pending_teams = db.info.setdefault("pending_teams_by_id", {})
    pending_teams_by_natural_key = db.info.setdefault("pending_teams_by_natural_key", {})
    natural_key = (slug, country_code, team_type)
    team = (
        db.get(Team, team_id)
        or pending_teams.get(team_id)
        or pending_teams_by_natural_key.get(natural_key)
    )
    if team is None:
        team = db.scalars(
            select(Team).where(
                Team.slug == slug,
                Team.country_code == country_code,
                Team.team_type == team_type,
            )
        ).one_or_none()
    if team is None:
        team = Team(id=team_id)
        pending_teams[team_id] = team
        db.add(team)

    pending_teams[team.id] = team
    pending_teams_by_natural_key[natural_key] = team
    team.slug = slug
    team.canonical_name = canonical_name
    team.country_code = country_code
    team.team_type = team_type

    upsert_mapping(
        db,
        source=str(payload["source"]),
        entity_type="team",
        source_key=source_key,
        source_name=canonical_name,
        canonical_id=team.id,
    )
    return team


def upsert_player(db: Session, payload: dict[str, object]) -> Player:
    source_key = source_key_for_player(payload)
    canonical_name = str(payload["canonical_name"])
    slug = slugify(canonical_name)
    country_code = payload.get("country_code") and str(payload["country_code"])
    primary_position = payload.get("primary_position") and str(payload["primary_position"])
    player_id = str(
        payload.get("id")
        or stable_entity_id("player", canonical_name, country_code, source_key, readable=canonical_name)
    )

    pending_players = db.info.setdefault("pending_players_by_id", {})
    pending_players_by_natural_key = db.info.setdefault("pending_players_by_natural_key", {})
    natural_key = (slug, country_code)
    player = (
        db.get(Player, player_id)
        or pending_players.get(player_id)
        or pending_players_by_natural_key.get(natural_key)
    )
    if player is None:
        player = db.scalars(
            select(Player).where(
                Player.slug == slug,
                Player.country_code == country_code,
            )
        ).one_or_none()
    if player is None:
        player = Player(id=player_id)
        pending_players[player_id] = player
        db.add(player)

    pending_players[player.id] = player
    pending_players_by_natural_key[natural_key] = player
    player.slug = slug
    player.canonical_name = canonical_name
    player.birth_date = parse_date(payload.get("birth_date") and str(payload["birth_date"]))
    player.primary_position = primary_position
    player.position_group = position_group_for(payload.get("position_group") or primary_position)
    player.country_code = country_code

    upsert_mapping(
        db,
        source=str(payload["source"]),
        entity_type="player",
        source_key=source_key,
        source_name=canonical_name,
        canonical_id=player.id,
    )
    return player


def resolve_source_mapping(
    db: Session, *, source: str, entity_type: str, source_key: str
) -> SourceEntityMapping:
    mapping = db.scalars(
        select(SourceEntityMapping).where(
            SourceEntityMapping.source == source,
            SourceEntityMapping.entity_type == entity_type,
            SourceEntityMapping.source_key == source_key,
        )
    ).one_or_none()
    if mapping is None:
        raise ValueError(f"Missing source mapping: {source}:{entity_type}:{source_key}")
    return mapping


def resolve_team_id(db: Session, payload: dict[str, object]) -> str:
    if payload.get("team_id"):
        return str(payload["team_id"])
    mapping = resolve_source_mapping(
        db,
        source=str(payload["source"]),
        entity_type="team",
        source_key=str(payload["team_source_id"]),
    )
    return mapping.canonical_id


def resolve_player_id(db: Session, payload: dict[str, object]) -> str:
    if payload.get("player_id"):
        return str(payload["player_id"])
    mapping = resolve_source_mapping(
        db,
        source=str(payload["source"]),
        entity_type="player",
        source_key=str(payload["player_source_id"]),
    )
    return mapping.canonical_id


def resolve_match_id(db: Session, payload: dict[str, object]) -> str:
    if payload.get("match_id"):
        return str(payload["match_id"])
    mapping = resolve_source_mapping(
        db,
        source=str(payload["source"]),
        entity_type="match",
        source_key=str(payload["match_source_id"]),
    )
    return mapping.canonical_id


def season_for_key(db: Session, *, competition_id: str, season_key: str) -> Season:
    season = db.scalars(
        select(Season).where(
            Season.competition_id == competition_id,
            Season.season_key == season_key,
        )
    ).one_or_none()
    if season is None:
        raise ValueError(f"Missing season: {competition_id}:{season_key}")
    return season


def upsert_match(db: Session, payload: dict[str, object]) -> Match:
    source = str(payload["source"])
    source_match_id = str(payload["source_match_id"])
    competition_id = str(payload["competition_id"])
    season = season_for_key(
        db, competition_id=competition_id, season_key=str(payload["season_key"])
    )
    home_mapping = resolve_source_mapping(
        db,
        source=source,
        entity_type="team",
        source_key=str(payload["home_team_source_id"]),
    )
    away_mapping = resolve_source_mapping(
        db,
        source=source,
        entity_type="team",
        source_key=str(payload["away_team_source_id"]),
    )
    match_id = str(
        payload.get("id")
        or stable_entity_id("match", source, source_match_id, readable=source_match_id)
    )
    match = db.get(Match, match_id)
    if match is None:
        match = Match(id=match_id, source=source, source_match_id=source_match_id)
        db.add(match)

    match.competition_id = competition_id
    match.season_id = season.id
    match.home_team_id = home_mapping.canonical_id
    match.away_team_id = away_mapping.canonical_id
    match.kickoff_at = parse_datetime(str(payload["kickoff_at"]))
    match.stage = payload.get("stage") and str(payload["stage"])
    match.round = payload.get("round") and str(payload["round"])
    match.status = str(payload["status"])
    match.home_score_ft = payload.get("home_score_ft")
    match.away_score_ft = payload.get("away_score_ft")
    match.target_wdl = build_target_wdl(
        match.status, match.home_score_ft, match.away_score_ft
    )
    match.is_neutral_site = bool(payload.get("is_neutral_site", False))
    match.venue_type = str(payload.get("venue_type") or "home_away")
    match.venue_name = payload.get("venue_name") and str(payload["venue_name"])
    match.venue_city = payload.get("venue_city") and str(payload["venue_city"])
    match.venue_country_code = payload.get("venue_country_code") and str(
        payload["venue_country_code"]
    )

    upsert_mapping(
        db,
        source=source,
        entity_type="match",
        source_key=source_match_id,
        source_name=f"{match.home_team_id} vs {match.away_team_id}",
        canonical_id=match.id,
    )
    return match


def upsert_team_membership(db: Session, payload: dict[str, object]) -> TeamMembership:
    team_id = resolve_team_id(db, payload)
    player_id = resolve_player_id(db, payload)
    membership_id = str(
        payload.get("id")
        or stable_entity_id(
            "membership",
            team_id,
            player_id,
            payload.get("valid_from"),
            readable=player_id,
        )
    )
    membership = db.get(TeamMembership, membership_id)
    if membership is None:
        membership = TeamMembership(id=membership_id, team_id=team_id, player_id=player_id)
        db.add(membership)

    membership.valid_from = parse_optional_datetime(payload.get("valid_from"))
    membership.valid_to = parse_optional_datetime(payload.get("valid_to"))
    membership.as_of_date = parse_datetime(payload["as_of_date"])
    membership.squad_status = str(payload.get("squad_status") or "active")
    membership.shirt_number = payload.get("shirt_number")  # type: ignore[assignment]
    return membership


def upsert_player_value(db: Session, payload: dict[str, object]) -> PlayerValue:
    team_id = resolve_team_id(db, payload)
    player_id = resolve_player_id(db, payload)
    as_of_date = parse_datetime(payload["as_of_date"])
    value_id = str(
        payload.get("id")
        or stable_entity_id(
            "player_value",
            team_id,
            player_id,
            as_of_date.isoformat(),
            payload.get("source", ""),
            readable=player_id,
        )
    )
    value = db.get(PlayerValue, value_id)
    if value is None:
        value = PlayerValue(id=value_id, team_id=team_id, player_id=player_id)
        db.add(value)

    value.as_of_date = as_of_date
    value.market_value = float(payload["market_value"])
    value.currency = payload.get("currency") and str(payload["currency"])
    value.source = str(payload.get("source") or "unknown")
    return value


def upsert_player_rating(db: Session, payload: dict[str, object]) -> PlayerRating:
    player_id = resolve_player_id(db, payload)
    team_id = (
        resolve_team_id(db, payload)
        if payload.get("team_id") or payload.get("team_source_id")
        else None
    )
    as_of_date = parse_datetime(payload["as_of_date"])
    rating_type = str(payload["rating_type"])
    rating_id = str(
        payload.get("id")
        or stable_entity_id(
            "player_rating",
            player_id,
            team_id,
            rating_type,
            as_of_date.isoformat(),
            payload.get("source", ""),
            readable=player_id,
        )
    )
    rating = db.get(PlayerRating, rating_id)
    if rating is None:
        rating = PlayerRating(id=rating_id, player_id=player_id)
        db.add(rating)

    rating.team_id = team_id
    rating.as_of_date = as_of_date
    rating.rating_type = rating_type
    rating.rating_value = float(payload["rating_value"])
    rating.uncertainty = (
        None if payload.get("uncertainty") is None else float(payload["uncertainty"])
    )
    rating.source = str(payload.get("source") or "unknown")
    rating.model_version = payload.get("model_version") and str(payload["model_version"])
    rating.metadata_json = dict(payload.get("metadata_json") or {})
    return rating


def upsert_team_rating(db: Session, payload: dict[str, object]) -> TeamRating:
    team_id = resolve_team_id(db, payload)
    as_of_date = parse_datetime(payload["as_of_date"])
    rating_type = str(payload["rating_type"])
    rating_id = str(
        payload.get("id")
        or stable_entity_id(
            "team_rating",
            team_id,
            rating_type,
            as_of_date.isoformat(),
            payload.get("source", ""),
            readable=team_id,
        )
    )
    rating = db.get(TeamRating, rating_id)
    if rating is None:
        rating = TeamRating(id=rating_id, team_id=team_id)
        db.add(rating)

    rating.as_of_date = as_of_date
    rating.rating_type = rating_type
    rating.rating_value = float(payload["rating_value"])
    rating.uncertainty = (
        None if payload.get("uncertainty") is None else float(payload["uncertainty"])
    )
    rating.source = str(payload.get("source") or "unknown")
    rating.model_version = payload.get("model_version") and str(payload["model_version"])
    rating.metadata_json = dict(payload.get("metadata_json") or {})
    return rating


def upsert_player_match_stat(db: Session, payload: dict[str, object]) -> PlayerMatchStat:
    match_id = resolve_match_id(db, payload)
    team_id = resolve_team_id(db, payload)
    player_id = resolve_player_id(db, payload)
    stat_id = str(
        payload.get("id")
        or stable_entity_id("player_stat", match_id, team_id, player_id, readable=player_id)
    )
    stat = db.get(PlayerMatchStat, stat_id)
    if stat is None:
        stat = db.scalars(
            select(PlayerMatchStat).where(
                PlayerMatchStat.match_id == match_id,
                PlayerMatchStat.team_id == team_id,
                PlayerMatchStat.player_id == player_id,
            )
        ).one_or_none()
    if stat is None:
        stat = PlayerMatchStat(
            id=stat_id,
            match_id=match_id,
            team_id=team_id,
            player_id=player_id,
        )
        db.add(stat)

    stat.as_of_date = parse_datetime(payload["as_of_date"])
    stat.position = payload.get("position") and str(payload["position"])
    stat.position_group = position_group_for(payload.get("position_group") or stat.position)
    stat.is_starter = bool(payload.get("is_starter", False))
    stat.minutes = int(payload.get("minutes") or 0)
    stat.source = str(payload.get("source") or "unknown")
    stat.metadata_json = dict(payload.get("metadata_json") or {})
    return stat


def upsert_team_match_stat(db: Session, payload: dict[str, object]) -> TeamMatchStat:
    resolution_payload = _mapping_resolution_payload(payload)
    match_id = resolve_match_id(db, resolution_payload)
    team_id = resolve_team_id(db, resolution_payload)
    source = str(payload.get("source") or "unknown")
    as_of_date = parse_datetime(payload["as_of_date"])
    stat_id = str(
        payload.get("id")
        or stable_entity_id(
            "team_stat",
            match_id,
            team_id,
            source,
            readable=match_id,
        )
    )
    stat = db.get(TeamMatchStat, stat_id)
    if stat is None:
        stat = TeamMatchStat(id=stat_id, match_id=match_id, team_id=team_id)
        db.add(stat)

    stat.as_of_date = as_of_date
    stat.shots = _optional_float(payload.get("shots"))
    stat.shots_on_target = _optional_float(payload.get("shots_on_target"))
    stat.xg = _optional_float(payload.get("xg"))
    stat.possession = _optional_float(payload.get("possession"))
    stat.crosses = _optional_float(payload.get("crosses"))
    stat.long_balls = _optional_float(payload.get("long_balls"))
    stat.set_piece_xg = _optional_float(payload.get("set_piece_xg"))
    stat.pressing_proxy = _optional_float(payload.get("pressing_proxy"))
    stat.fouls = _optional_float(payload.get("fouls"))
    stat.source = source
    stat.metadata_json = dict(payload.get("metadata_json") or {})
    return stat


def upsert_lineup(db: Session, payload: dict[str, object]) -> Lineup:
    match_id = resolve_match_id(db, payload)
    team_id = resolve_team_id(db, payload)
    lineup_id = str(
        payload.get("id")
        or stable_entity_id(
            "lineup",
            match_id,
            team_id,
            payload.get("status"),
            payload.get("as_of_date"),
            readable=match_id,
        )
    )
    lineup = db.get(Lineup, lineup_id)
    if lineup is None:
        lineup = Lineup(id=lineup_id, match_id=match_id, team_id=team_id)
        db.add(lineup)

    lineup.status = str(payload.get("status") or "confirmed")
    lineup.formation = payload.get("formation") and str(payload["formation"])
    lineup.as_of_date = parse_optional_datetime(payload.get("as_of_date"))
    lineup.source = str(payload.get("source") or "unknown")
    return lineup


def upsert_lineup_player(db: Session, payload: dict[str, object]) -> LineupPlayer:
    team_id = resolve_team_id(db, payload)
    player_id = resolve_player_id(db, payload)
    lineup_id = str(payload["lineup_id"])
    lineup_player_id = str(
        payload.get("id")
        or stable_entity_id("lineup_player", lineup_id, player_id, readable=player_id)
    )
    lineup_player = db.get(LineupPlayer, lineup_player_id)
    if lineup_player is None:
        lineup_player = db.scalars(
            select(LineupPlayer).where(
                LineupPlayer.lineup_id == lineup_id,
                LineupPlayer.player_id == player_id,
            )
        ).first()
    if lineup_player is None:
        lineup_player = LineupPlayer(
            id=lineup_player_id,
            lineup_id=lineup_id,
            team_id=team_id,
            player_id=player_id,
        )
        db.add(lineup_player)

    lineup_player.is_starter = bool(payload.get("is_starter", True))
    lineup_player.position = payload.get("position") and str(payload["position"])
    lineup_player.position_group = position_group_for(
        payload.get("position_group") or lineup_player.position
    )
    lineup_player.sort_order = int(payload.get("sort_order") or 0)
    lineup_player.minutes = payload.get("minutes")  # type: ignore[assignment]
    return lineup_player


def upsert_standing_snapshot(db: Session, payload: dict[str, object]) -> StandingSnapshot:
    team_id = resolve_team_id(db, _mapping_resolution_payload(payload))
    competition_id = str(payload["competition_id"])
    as_of_date = parse_datetime(payload["as_of_date"])
    source = str(payload.get("source") or "unknown")
    snapshot_id = str(
        payload.get("id")
        or stable_entity_id(
            "standing",
            competition_id,
            payload.get("season_id"),
            team_id,
            as_of_date.isoformat(),
            source,
            readable=team_id,
        )
    )
    snapshot = db.get(StandingSnapshot, snapshot_id)
    if snapshot is None:
        snapshot = StandingSnapshot(
            id=snapshot_id,
            competition_id=competition_id,
            team_id=team_id,
        )
        db.add(snapshot)

    snapshot.season_id = payload.get("season_id") and str(payload["season_id"])
    snapshot.as_of_date = as_of_date
    snapshot.stage = payload.get("stage") and str(payload["stage"])
    snapshot.round = payload.get("round") and str(payload["round"])
    snapshot.played = int(payload.get("played") or 0)
    snapshot.won = int(payload.get("won") or 0)
    snapshot.drawn = int(payload.get("drawn") or 0)
    snapshot.lost = int(payload.get("lost") or 0)
    snapshot.goals_for = int(payload.get("goals_for") or 0)
    snapshot.goals_against = int(payload.get("goals_against") or 0)
    snapshot.points = int(payload.get("points") or 0)
    snapshot.source = source
    snapshot.metadata_json = dict(payload.get("metadata_json") or {})
    return snapshot


def upsert_external_consensus_snapshot(
    db: Session,
    payload: dict[str, object],
) -> ExternalConsensusSnapshot:
    match_id = resolve_match_id(db, payload)
    as_of_date = parse_datetime(payload["as_of_date"])
    source = str(payload.get("source") or "unknown")
    snapshot_id = str(
        payload.get("id")
        or stable_entity_id(
            "consensus",
            match_id,
            source,
            as_of_date.isoformat(),
            readable=match_id,
        )
    )
    snapshot = db.get(ExternalConsensusSnapshot, snapshot_id)
    if snapshot is None:
        snapshot = ExternalConsensusSnapshot(id=snapshot_id, match_id=match_id)
        db.add(snapshot)

    snapshot.as_of_date = as_of_date
    snapshot.source = source
    snapshot.p_home = float(payload["p_home"])
    snapshot.p_draw = float(payload["p_draw"])
    snapshot.p_away = float(payload["p_away"])
    snapshot.consensus_entropy = _optional_float(payload.get("consensus_entropy"))
    snapshot.metadata_json = dict(payload.get("metadata_json") or {})
    return snapshot


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def _mapping_resolution_payload(payload: dict[str, object]) -> dict[str, object]:
    mapping_source = payload.get("mapping_source")
    if not mapping_source:
        return payload
    resolution_payload = dict(payload)
    resolution_payload["source"] = str(mapping_source)
    return resolution_payload
