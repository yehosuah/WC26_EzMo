from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Literal, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import (
    Lineup,
    Match,
    PlayerAvailabilitySnapshot,
    Player,
    PlayerMatchStat,
    PlayerRating,
    PlayerValue,
    TeamMembership,
)

LineupStatus = Literal["unavailable", "expected", "confirmed"]

POSITION_ALIASES = {
    "gk": "GK",
    "goalkeeper": "GK",
    "keeper": "GK",
    "cb": "CB",
    "center back": "CB",
    "centre back": "CB",
    "central defender": "CB",
    "fb": "FB",
    "fullback": "FB",
    "full-back": "FB",
    "lb": "FB",
    "rb": "FB",
    "lwb": "FB",
    "rwb": "FB",
    "dm": "DM",
    "cdm": "DM",
    "defensive midfield": "DM",
    "cm": "CM",
    "central midfield": "CM",
    "midfield": "CM",
    "am": "AM",
    "cam": "AM",
    "attacking midfield": "AM",
    "winger": "Winger",
    "lw": "Winger",
    "rw": "Winger",
    "wide forward": "Winger",
    "st": "ST",
    "cf": "ST",
    "striker": "ST",
    "forward": "ST",
}

FORMATION_SLOTS: dict[str, list[str]] = {
    "4-3-3": ["GK", "CB", "CB", "FB", "FB", "DM", "CM", "CM", "Winger", "Winger", "ST"],
    "4-2-3-1": ["GK", "CB", "CB", "FB", "FB", "DM", "DM", "AM", "Winger", "Winger", "ST"],
    "4-4-2": ["GK", "CB", "CB", "FB", "FB", "CM", "CM", "Winger", "Winger", "ST", "ST"],
    "3-4-3": ["GK", "CB", "CB", "CB", "FB", "FB", "CM", "CM", "Winger", "Winger", "ST"],
    "3-5-2": ["GK", "CB", "CB", "CB", "FB", "FB", "DM", "CM", "CM", "ST", "ST"],
    "5-3-2": ["GK", "CB", "CB", "CB", "FB", "FB", "DM", "CM", "CM", "ST", "ST"],
}

SLOT_ELIGIBILITY = {
    "GK": {"GK"},
    "CB": {"CB"},
    "FB": {"FB", "CB"},
    "DM": {"DM", "CM"},
    "CM": {"CM", "DM", "AM"},
    "AM": {"AM", "CM", "Winger"},
    "Winger": {"Winger", "AM", "ST"},
    "ST": {"ST", "Winger"},
}

SLOT_PRIORITY = {
    "GK": 0,
    "CB": 1,
    "FB": 2,
    "DM": 3,
    "CM": 4,
    "AM": 5,
    "Winger": 6,
    "ST": 7,
}

POSITION_BUCKETS = {
    "GK": "gk",
    "CB": "defense",
    "FB": "defense",
    "DM": "midfield",
    "CM": "midfield",
    "AM": "midfield",
    "Winger": "attack",
    "ST": "attack",
}

AVAILABILITY_SNAPSHOT_FRESHNESS_HOURS = 6
AVAILABILITY_SNAPSHOT_FUTURE_TOLERANCE_SECONDS = 900


@dataclass(frozen=True)
class LineupWarning:
    code: str
    message: str
    severity: str = "warning"
    team_id: Optional[str] = None
    player_id: Optional[str] = None


@dataclass(frozen=True)
class PlayerCandidate:
    player_id: str
    team_id: str
    player_name: str
    primary_position: Optional[str]
    position_group: str
    start_score: float
    started_last_match: float
    starts_last_5: int
    minutes_last_5: int
    season_minutes_share: float
    recent_minutes_missing: bool
    market_value: Optional[float]
    market_value_currency: Optional[str]
    market_value_as_of: Optional[datetime]
    market_value_missing: bool
    player_rating: Optional[float] = None
    player_rating_uncertainty: Optional[float] = None
    player_rating_source: Optional[str] = None
    projected_xi_probability: Optional[float] = None
    availability_status: Optional[str] = None
    club_minutes_90d: Optional[int] = None


@dataclass(frozen=True)
class LineupStarter:
    player_id: str
    player_name: str
    team_id: str
    primary_position: Optional[str]
    position_group: str
    assigned_position: str
    start_score: float
    started_last_match: float
    starts_last_5: int
    minutes_last_5: int
    season_minutes_share: float
    recent_minutes_missing: bool
    market_value: Optional[float]
    market_value_currency: Optional[str]
    market_value_as_of: Optional[datetime]
    market_value_missing: bool
    player_rating: Optional[float] = None
    player_rating_uncertainty: Optional[float] = None
    player_rating_source: Optional[str] = None
    projected_xi_probability: Optional[float] = None
    availability_status: Optional[str] = None
    club_minutes_90d: Optional[int] = None


@dataclass(frozen=True)
class ExpectedLineup:
    formation: str
    starters: list[LineupStarter]
    total_start_score: float


@dataclass(frozen=True)
class TeamLineup:
    team_id: str
    status: LineupStatus
    formation: Optional[str]
    starters: list[LineupStarter]
    warnings: list[LineupWarning]
    lineup_certainty: float
    expected_xi_value: float
    expected_missing_value: int
    position_values: dict[str, float]


@dataclass(frozen=True)
class MatchLineupSnapshotData:
    match_id: str
    prediction_time_utc: datetime
    home: TeamLineup
    away: TeamLineup
    features: dict[str, float]
    warnings: list[LineupWarning]
    player_impacts: list[dict[str, object]]

    def to_feature_json(self) -> dict[str, object]:
        return {
            "match_id": self.match_id,
            "prediction_time_utc": self.prediction_time_utc.isoformat(),
            "home": _team_lineup_to_json(self.home),
            "away": _team_lineup_to_json(self.away),
            "features": self.features,
            "warnings": [asdict(warning) for warning in self.warnings],
            "player_impacts": self.player_impacts,
        }


def position_group_for(position: Optional[str]) -> str:
    if not position:
        return "CM"
    normalized = str(position).strip().lower().replace("_", " ")
    return POSITION_ALIASES.get(normalized, str(position).strip())


def latest_player_values(
    db: Session,
    *,
    team_id: str,
    player_ids: Iterable[str],
    prediction_time_utc: datetime,
) -> dict[str, PlayerValue]:
    ids = list(player_ids)
    if not ids:
        return {}
    rows = db.scalars(
        select(PlayerValue)
        .where(
            PlayerValue.team_id == team_id,
            PlayerValue.player_id.in_(ids),
            PlayerValue.as_of_date <= prediction_time_utc,
        )
        .order_by(PlayerValue.player_id.asc(), PlayerValue.as_of_date.desc(), PlayerValue.id.desc())
    ).all()
    latest: dict[str, PlayerValue] = {}
    for value in rows:
        latest.setdefault(value.player_id, value)
    return latest


def latest_player_ratings(
    db: Session,
    *,
    team_id: str,
    player_ids: Iterable[str],
    prediction_time_utc: datetime,
) -> dict[str, PlayerRating]:
    ids = list(player_ids)
    if not ids:
        return {}
    rows = db.scalars(
        select(PlayerRating)
        .where(
            PlayerRating.player_id.in_(ids),
            PlayerRating.as_of_date <= prediction_time_utc,
            or_(PlayerRating.team_id == team_id, PlayerRating.team_id.is_(None)),
        )
        .order_by(PlayerRating.player_id.asc(), PlayerRating.as_of_date.desc(), PlayerRating.id.desc())
    ).all()
    latest: dict[str, PlayerRating] = {}
    for rating in rows:
        existing = latest.get(rating.player_id)
        if existing is None or _rating_priority(rating) < _rating_priority(existing):
            latest[rating.player_id] = rating
    return latest


def latest_player_availability_snapshots(
    db: Session,
    *,
    match_id: str | None,
    team_id: str,
    player_ids: Iterable[str],
    prediction_time_utc: datetime,
) -> dict[str, PlayerAvailabilitySnapshot]:
    ids = list(player_ids)
    if match_id is None or not ids:
        return {}
    prediction_time = ensure_utc(prediction_time_utc)
    oldest_allowed = prediction_time - timedelta(hours=AVAILABILITY_SNAPSHOT_FRESHNESS_HOURS)
    newest_allowed = prediction_time + timedelta(seconds=AVAILABILITY_SNAPSHOT_FUTURE_TOLERANCE_SECONDS)
    rows = db.scalars(
        select(PlayerAvailabilitySnapshot)
        .where(
            PlayerAvailabilitySnapshot.match_id == match_id,
            PlayerAvailabilitySnapshot.team_id == team_id,
            PlayerAvailabilitySnapshot.player_id.in_(ids),
            PlayerAvailabilitySnapshot.as_of >= oldest_allowed,
            PlayerAvailabilitySnapshot.as_of <= newest_allowed,
        )
        .order_by(
            PlayerAvailabilitySnapshot.player_id.asc(),
            PlayerAvailabilitySnapshot.as_of.desc(),
            PlayerAvailabilitySnapshot.imported_at.desc(),
            PlayerAvailabilitySnapshot.id.desc(),
        )
    ).all()
    latest: dict[str, PlayerAvailabilitySnapshot] = {}
    for snapshot in rows:
        latest.setdefault(snapshot.player_id, snapshot)
    return latest


def build_player_candidates(
    db: Session,
    *,
    match: Match | None = None,
    team_id: str,
    prediction_time_utc: datetime,
) -> list[PlayerCandidate]:
    memberships = db.scalars(
        select(TeamMembership)
        .where(
            TeamMembership.team_id == team_id,
            TeamMembership.as_of_date <= prediction_time_utc,
            TeamMembership.squad_status == "active",
            or_(TeamMembership.valid_from.is_(None), TeamMembership.valid_from <= prediction_time_utc),
            or_(TeamMembership.valid_to.is_(None), TeamMembership.valid_to > prediction_time_utc),
        )
        .order_by(TeamMembership.player_id.asc(), TeamMembership.as_of_date.desc())
    ).all()
    player_ids = _unique_ordered(membership.player_id for membership in memberships)
    if not player_ids:
        return []

    players = {
        player.id: player
        for player in db.scalars(select(Player).where(Player.id.in_(player_ids))).all()
    }
    values = latest_player_values(
        db,
        team_id=team_id,
        player_ids=player_ids,
        prediction_time_utc=prediction_time_utc,
    )
    ratings = latest_player_ratings(
        db,
        team_id=team_id,
        player_ids=player_ids,
        prediction_time_utc=prediction_time_utc,
    )
    availability_snapshots = latest_player_availability_snapshots(
        db,
        match_id=match.id if match is not None else None,
        team_id=team_id,
        player_ids=player_ids,
        prediction_time_utc=prediction_time_utc,
    )
    stat_rows = db.execute(
        select(PlayerMatchStat, Match)
        .join(Match, PlayerMatchStat.match_id == Match.id)
        .where(
            PlayerMatchStat.team_id == team_id,
            PlayerMatchStat.player_id.in_(player_ids),
            PlayerMatchStat.as_of_date <= prediction_time_utc,
            Match.kickoff_at < prediction_time_utc,
        )
        .order_by(Match.kickoff_at.desc(), PlayerMatchStat.id.asc())
    ).all()
    stats_by_player: dict[str, list[PlayerMatchStat]] = {player_id: [] for player_id in player_ids}
    for stat, _match in stat_rows:
        stats_by_player.setdefault(stat.player_id, []).append(stat)

    team_match_count = db.scalar(
        select(Match.id)
        .where(
            or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
            Match.kickoff_at < prediction_time_utc,
        )
        .limit(1)
    )
    denominator_matches = max(
        1,
        len(
            {
                match_id
                for match_id in db.scalars(
                    select(Match.id).where(
                        or_(Match.home_team_id == team_id, Match.away_team_id == team_id),
                        Match.kickoff_at < prediction_time_utc,
                    )
                ).all()
            }
        )
        if team_match_count
        else 1,
    )

    candidates: list[PlayerCandidate] = []
    for player_id in player_ids:
        player = players[player_id]
        player_stats = stats_by_player.get(player_id, [])
        recent_stats = player_stats[:5]
        started_last_match = 1.0 if recent_stats and recent_stats[0].is_starter else 0.0
        starts_last_5 = sum(1 for stat in recent_stats if stat.is_starter)
        minutes_last_5 = sum(max(0, stat.minutes) for stat in recent_stats)
        season_minutes = sum(max(0, stat.minutes) for stat in player_stats)
        season_minutes_share = min(1.0, season_minutes / float(90 * denominator_matches))
        base_start_score = (
            0.45 * started_last_match
            + 0.25 * (starts_last_5 / 5.0)
            + 0.20 * min(1.0, minutes_last_5 / 450.0)
            + 0.10 * season_minutes_share
        )
        value = values.get(player_id)
        rating = ratings.get(player_id)
        availability_snapshot = availability_snapshots.get(player_id)
        projected_probability = _projected_xi_probability(rating)
        availability_status = (
            _snapshot_availability_status(availability_snapshot)
            or _availability_status(rating)
        )
        start_score = _availability_multiplier(availability_status) * (
            (
                0.55 * projected_probability
                + 0.20 * started_last_match
                + 0.15 * (starts_last_5 / 5.0)
                + 0.10 * season_minutes_share
            )
            if projected_probability is not None
            else base_start_score
        )
        candidates.append(
            PlayerCandidate(
                player_id=player.id,
                team_id=team_id,
                player_name=player.canonical_name,
                primary_position=player.primary_position,
                position_group=position_group_for(player.position_group or player.primary_position),
                start_score=round(start_score, 6),
                started_last_match=started_last_match,
                starts_last_5=starts_last_5,
                minutes_last_5=minutes_last_5,
                season_minutes_share=round(season_minutes_share, 6),
                recent_minutes_missing=len(player_stats) == 0,
                market_value=value.market_value if value else None,
                market_value_currency=value.currency if value else None,
                market_value_as_of=value.as_of_date if value else None,
                market_value_missing=value is None,
                player_rating=rating.rating_value if rating else None,
                player_rating_uncertainty=rating.uncertainty if rating else None,
                player_rating_source=rating.source if rating else None,
                projected_xi_probability=projected_probability,
                availability_status=availability_status,
                club_minutes_90d=_club_minutes_90d(rating),
            )
        )
    return candidates


def select_expected_xi(candidates: list[PlayerCandidate]) -> Optional[ExpectedLineup]:
    best: Optional[ExpectedLineup] = None
    for formation, slots in FORMATION_SLOTS.items():
        selected = _select_slots(candidates, slots)
        if selected is None:
            continue
        lineup = ExpectedLineup(
            formation=formation,
            starters=[_starter_from_candidate(candidate, slot) for slot, candidate in selected],
            total_start_score=round(sum(candidate.start_score for _slot, candidate in selected), 6),
        )
        if best is None or lineup.total_start_score > best.total_start_score:
            best = lineup
    return best


def build_team_lineup(
    db: Session,
    *,
    match: Match,
    team_id: str,
    prediction_time_utc: datetime,
) -> TeamLineup:
    warnings: list[LineupWarning] = []
    confirmed = _eligible_confirmed_lineup(
        db,
        match=match,
        team_id=team_id,
        prediction_time_utc=prediction_time_utc,
        warnings=warnings,
    )
    if confirmed is not None:
        return confirmed

    candidates = build_player_candidates(
        db,
        match=match,
        team_id=team_id,
        prediction_time_utc=prediction_time_utc,
    )
    expected = select_expected_xi(candidates)
    if expected is None:
        warnings.append(
            LineupWarning(
                code="incomplete_squad_mapping",
                team_id=team_id,
                message="Expected XI unavailable because fewer than 11 eligible players fit common formations.",
            )
        )
        return _aggregate_team_lineup(
            team_id=team_id,
            status="unavailable",
            formation=None,
            starters=[],
            warnings=warnings,
        )

    return _aggregate_team_lineup(
        team_id=team_id,
        status="expected",
        formation=expected.formation,
        starters=expected.starters,
        warnings=warnings,
    )


def build_match_lineup_snapshot(
    db: Session,
    *,
    match: Match,
    match_prediction_id: str,
    prediction_time_utc: datetime,
) -> MatchLineupSnapshotData:
    del match_prediction_id
    home = build_team_lineup(
        db,
        match=match,
        team_id=match.home_team_id,
        prediction_time_utc=prediction_time_utc,
    )
    away = build_team_lineup(
        db,
        match=match,
        team_id=match.away_team_id,
        prediction_time_utc=prediction_time_utc,
    )
    features = {
        "expected_xi_value_home": home.expected_xi_value,
        "expected_xi_value_away": away.expected_xi_value,
        "xi_value_diff": home.expected_xi_value - away.expected_xi_value,
        "attack_value_vs_defense_diff": (
            home.position_values["attack"]
            - away.position_values["defense"]
            - away.position_values["attack"]
            + home.position_values["defense"]
        ),
        "midfield_value_diff": home.position_values["midfield"] - away.position_values["midfield"],
        "gk_value_diff": home.position_values["gk"] - away.position_values["gk"],
        "expected_missing_value_home": float(home.expected_missing_value),
        "expected_missing_value_away": float(away.expected_missing_value),
        "lineup_certainty_home": home.lineup_certainty,
        "lineup_certainty_away": away.lineup_certainty,
        "lineup_certainty_diff": home.lineup_certainty - away.lineup_certainty,
    }
    warnings = home.warnings + away.warnings
    return MatchLineupSnapshotData(
        match_id=match.id,
        prediction_time_utc=ensure_utc(prediction_time_utc),
        home=home,
        away=away,
        features={key: round(value, 6) for key, value in features.items()},
        warnings=warnings,
        player_impacts=_player_impacts(home, side="home") + _player_impacts(away, side="away"),
    )


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _eligible_confirmed_lineup(
    db: Session,
    *,
    match: Match,
    team_id: str,
    prediction_time_utc: datetime,
    warnings: list[LineupWarning],
) -> Optional[TeamLineup]:
    lineups = db.scalars(
        select(Lineup).where(
            Lineup.match_id == match.id,
            Lineup.team_id == team_id,
            Lineup.status == "confirmed",
        )
    ).all()
    sorted_lineups = sorted(
        lineups,
        key=lambda lineup: (ensure_utc(lineup.as_of_date) if lineup.as_of_date else datetime.min.replace(tzinfo=timezone.utc), lineup.id),
        reverse=True,
    )
    for lineup in sorted_lineups:
        if lineup.as_of_date is None:
            warnings.append(
                LineupWarning(
                    code="rejected_post_match_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it has no publish timestamp.",
                )
            )
            continue
        if ensure_utc(lineup.as_of_date) > ensure_utc(prediction_time_utc):
            warnings.append(
                LineupWarning(
                    code="rejected_future_confirmed_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it was published after prediction time.",
                )
            )
            continue
        if match.kickoff_at is not None and ensure_utc(lineup.as_of_date) > ensure_utc(
            match.kickoff_at
        ):
            warnings.append(
                LineupWarning(
                    code="rejected_post_kickoff_confirmed_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it was published after kickoff.",
                )
            )
            continue
        lineup_players = sorted(
            [lineup_player for lineup_player in lineup.players if lineup_player.is_starter],
            key=lambda lineup_player: (lineup_player.sort_order, lineup_player.id),
        )
        if len(lineup_players) != 11:
            warnings.append(
                LineupWarning(
                    code="incomplete_confirmed_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it does not contain exactly 11 starters.",
                )
            )
            continue
        player_ids = [lineup_player.player_id for lineup_player in lineup_players]
        players = {
            player.id: player
            for player in db.scalars(select(Player).where(Player.id.in_(player_ids))).all()
        }
        values = latest_player_values(
            db,
            team_id=team_id,
            player_ids=player_ids,
            prediction_time_utc=prediction_time_utc,
        )
        ratings = latest_player_ratings(
            db,
            team_id=team_id,
            player_ids=player_ids,
            prediction_time_utc=prediction_time_utc,
        )
        availability_snapshots = latest_player_availability_snapshots(
            db,
            match_id=match.id,
            team_id=team_id,
            player_ids=player_ids,
            prediction_time_utc=prediction_time_utc,
        )
        starters: list[LineupStarter] = []
        for lineup_player in lineup_players:
            player = players[lineup_player.player_id]
            value = values.get(player.id)
            rating = ratings.get(player.id)
            availability_snapshot = availability_snapshots.get(player.id)
            starters.append(
                LineupStarter(
                    player_id=player.id,
                    player_name=player.canonical_name,
                    team_id=team_id,
                    primary_position=player.primary_position,
                    position_group=position_group_for(lineup_player.position_group),
                    assigned_position=position_group_for(lineup_player.position),
                    start_score=1.0,
                    started_last_match=1.0,
                    starts_last_5=0,
                    minutes_last_5=0,
                    season_minutes_share=0.0,
                    recent_minutes_missing=False,
                    market_value=value.market_value if value else None,
                    market_value_currency=value.currency if value else None,
                    market_value_as_of=value.as_of_date if value else None,
                    market_value_missing=value is None,
                    player_rating=rating.rating_value if rating else None,
                    player_rating_uncertainty=rating.uncertainty if rating else None,
                    player_rating_source=rating.source if rating else None,
                    projected_xi_probability=_projected_xi_probability(rating),
                    availability_status=(
                        _snapshot_availability_status(availability_snapshot)
                        or _availability_status(rating)
                    ),
                    club_minutes_90d=_club_minutes_90d(rating),
                )
            )
        return _aggregate_team_lineup(
            team_id=team_id,
            status="confirmed",
            formation=lineup.formation,
            starters=starters,
            warnings=warnings,
        )
    return None


def _aggregate_team_lineup(
    *,
    team_id: str,
    status: LineupStatus,
    formation: Optional[str],
    starters: list[LineupStarter],
    warnings: list[LineupWarning],
) -> TeamLineup:
    position_values = {"attack": 0.0, "midfield": 0.0, "defense": 0.0, "gk": 0.0}
    for starter in starters:
        if starter.market_value is None:
            continue
        bucket = POSITION_BUCKETS.get(starter.position_group, "midfield")
        position_values[bucket] += starter.market_value

    missing_value_starters = [starter for starter in starters if starter.market_value_missing]
    missing_minutes_starters = [starter for starter in starters if starter.recent_minutes_missing]
    if missing_value_starters:
        warnings.append(
            LineupWarning(
                code="missing_player_values",
                team_id=team_id,
                message=f"{len(missing_value_starters)} expected starter(s) are missing market value data.",
            )
        )
    if missing_minutes_starters:
        warnings.append(
            LineupWarning(
                code="missing_recent_minutes",
                team_id=team_id,
                message=f"{len(missing_minutes_starters)} expected starter(s) are missing recent minutes data.",
            )
        )

    if status == "confirmed" and starters:
        certainty = 1.0
    elif starters:
        certainty = sum(starter.start_score for starter in starters) / len(starters)
    else:
        certainty = 0.0

    return TeamLineup(
        team_id=team_id,
        status=status,
        formation=formation,
        starters=starters,
        warnings=warnings,
        lineup_certainty=round(certainty, 6),
        expected_xi_value=round(sum(position_values.values()), 6),
        expected_missing_value=len(missing_value_starters),
        position_values={key: round(value, 6) for key, value in position_values.items()},
    )


def _select_slots(
    candidates: list[PlayerCandidate],
    slots: list[str],
) -> Optional[list[tuple[str, PlayerCandidate]]]:
    used: set[str] = set()
    remaining_slots = list(enumerate(slots))
    selected: list[tuple[str, PlayerCandidate]] = []

    while remaining_slots:
        remaining_slots.sort(
            key=lambda item: (
                _eligible_count(candidates, item[1], used),
                SLOT_PRIORITY[item[1]],
                item[0],
            )
        )
        _slot_index, slot = remaining_slots.pop(0)
        eligible = sorted(
            [
                candidate
                for candidate in candidates
                if candidate.player_id not in used
                and candidate.position_group in SLOT_ELIGIBILITY[slot]
            ],
            key=_candidate_rank,
        )
        if not eligible:
            return None
        choice = eligible[0]
        used.add(choice.player_id)
        selected.append((slot, choice))
    return selected


def _eligible_count(candidates: list[PlayerCandidate], slot: str, used: set[str]) -> int:
    return sum(
        1
        for candidate in candidates
        if candidate.player_id not in used and candidate.position_group in SLOT_ELIGIBILITY[slot]
    )


def _candidate_rank(
    candidate: PlayerCandidate,
) -> tuple[float, float, float, float, int, int, float, str, str]:
    return (
        -candidate.start_score,
        -(candidate.player_rating or 0.0),
        -(candidate.market_value or 0.0),
        -candidate.started_last_match,
        -candidate.starts_last_5,
        -candidate.minutes_last_5,
        -candidate.season_minutes_share,
        candidate.player_name,
        candidate.player_id,
    )


def _starter_from_candidate(candidate: PlayerCandidate, assigned_position: str) -> LineupStarter:
    return LineupStarter(
        player_id=candidate.player_id,
        player_name=candidate.player_name,
        team_id=candidate.team_id,
        primary_position=candidate.primary_position,
        position_group=candidate.position_group,
        assigned_position=assigned_position,
        start_score=candidate.start_score,
        started_last_match=candidate.started_last_match,
        starts_last_5=candidate.starts_last_5,
        minutes_last_5=candidate.minutes_last_5,
        season_minutes_share=candidate.season_minutes_share,
        recent_minutes_missing=candidate.recent_minutes_missing,
        market_value=candidate.market_value,
        market_value_currency=candidate.market_value_currency,
        market_value_as_of=candidate.market_value_as_of,
        market_value_missing=candidate.market_value_missing,
        player_rating=candidate.player_rating,
        player_rating_uncertainty=candidate.player_rating_uncertainty,
        player_rating_source=candidate.player_rating_source,
        projected_xi_probability=candidate.projected_xi_probability,
        availability_status=candidate.availability_status,
        club_minutes_90d=candidate.club_minutes_90d,
    )


def _unique_ordered(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def _team_lineup_to_json(lineup: TeamLineup) -> dict[str, object]:
    return {
        "team_id": lineup.team_id,
        "status": lineup.status,
        "formation": lineup.formation,
        "lineup_certainty": lineup.lineup_certainty,
        "expected_xi_value": lineup.expected_xi_value,
        "expected_missing_value": lineup.expected_missing_value,
        "position_values": lineup.position_values,
        "warnings": [asdict(warning) for warning in lineup.warnings],
        "starters": [_starter_to_json(starter) for starter in lineup.starters],
    }


def _starter_to_json(starter: LineupStarter) -> dict[str, object]:
    payload = asdict(starter)
    if starter.market_value_as_of is not None:
        payload["market_value_as_of"] = ensure_utc(starter.market_value_as_of).isoformat()
    return payload


def _rating_priority(rating: PlayerRating) -> tuple[int, float, str]:
    order = {
        "roster_quality": 0,
        "projected_value_index": 1,
        "start_probability_proxy": 2,
        "goal_threat_proxy": 3,
    }
    return (order.get(rating.rating_type, 10), -ensure_utc(rating.as_of_date).timestamp(), rating.id)


def _projected_xi_probability(rating: PlayerRating | None) -> float | None:
    if rating is None:
        return None
    metadata_value = rating.metadata_json.get("projected_xi_probability")
    if metadata_value is not None:
        return _bounded_probability(metadata_value)
    if rating.rating_type == "start_probability_proxy":
        return _bounded_probability(rating.rating_value)
    return None


def _bounded_probability(value: object) -> float:
    return round(max(0.0, min(1.0, float(value))), 6)


def _availability_status(rating: PlayerRating | None) -> str | None:
    if rating is None:
        return None
    status = rating.metadata_json.get("availability_status")
    if status is None:
        if rating.metadata_json.get("injury_status") in {"out", "injured"}:
            return "injured"
        if rating.metadata_json.get("suspension_status") in {"suspended", "out"}:
            return "suspended"
        return None
    return str(status).strip().lower().replace(" ", "_")


def _snapshot_availability_status(
    snapshot: PlayerAvailabilitySnapshot | None,
) -> str | None:
    if snapshot is None:
        return None
    return str(snapshot.status).strip().lower().replace(" ", "_")


def _availability_multiplier(status: str | None) -> float:
    if status is None:
        return 1.0
    return {
        "available": 1.0,
        "active": 1.0,
        "probable": 0.9,
        "questionable": 0.65,
        "doubtful": 0.35,
        "injured": 0.0,
        "suspended": 0.0,
        "out": 0.0,
        "unavailable": 0.0,
    }.get(status, 1.0)


def _club_minutes_90d(rating: PlayerRating | None) -> int | None:
    if rating is None:
        return None
    value = rating.metadata_json.get("club_minutes_90d")
    return None if value is None else int(value)


def _player_impacts(lineup: TeamLineup, *, side: str) -> list[dict[str, object]]:
    if lineup.expected_xi_value <= 0:
        return []
    impacts: list[dict[str, object]] = []
    for starter in lineup.starters:
        if starter.market_value is None:
            continue
        impacts.append(
            {
                "player_id": starter.player_id,
                "player_name": starter.player_name,
                "team_id": starter.team_id,
                "side": side,
                "position_group": starter.position_group,
                "market_value": starter.market_value,
                "market_value_currency": starter.market_value_currency,
                "start_score": starter.start_score,
                "xi_value_share": round(starter.market_value / lineup.expected_xi_value, 6),
                "impact_label": "XI value contribution",
            }
        )
    impacts.sort(key=lambda row: (-float(row["market_value"]), str(row["player_id"])))
    return impacts[:6]
