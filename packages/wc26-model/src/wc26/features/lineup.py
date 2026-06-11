from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Iterable, Literal, Optional

from wc26.features.player_value import (
    PlayerValueRecord,
    latest_player_values,
)

LineupStatus = Literal["unavailable", "expected", "confirmed"]

LINEUP_FEATURE_VERSION = "lineup_v0"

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


@dataclass(frozen=True)
class LineupWarning:
    code: str
    message: str
    severity: str = "warning"
    team_id: Optional[str] = None
    player_id: Optional[str] = None


@dataclass(frozen=True)
class PlayerProfile:
    player_id: str
    team_id: str
    player_name: str
    primary_position: Optional[str]
    position_group: Optional[str]


@dataclass(frozen=True)
class HistoricalAppearance:
    match_id: str
    team_id: str
    player_id: str
    position_group: str
    is_starter: bool
    minutes: int
    kickoff_at: datetime
    as_of_date: datetime
    formation: Optional[str] = None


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


@dataclass(frozen=True)
class ExpectedLineup:
    formation: str
    starters: list[LineupStarter]
    total_start_score: float


@dataclass(frozen=True)
class ConfirmedLineupStarter:
    player_id: str
    player_name: str
    primary_position: Optional[str]
    position_group: str
    assigned_position: str
    sort_order: int
    market_value: Optional[float] = None
    market_value_currency: Optional[str] = None
    market_value_as_of: Optional[datetime] = None


@dataclass(frozen=True)
class ConfirmedLineup:
    match_id: str
    team_id: str
    status: str
    formation: Optional[str]
    as_of_date: Optional[datetime]
    starters: list[ConfirmedLineupStarter]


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
class LineupFeatureResult:
    feature_version: str
    features: dict[str, float]
    warnings: list[LineupWarning]

    def to_feature_json(self) -> dict[str, object]:
        return {
            "feature_version": self.feature_version,
            "features": self.features,
            "warnings": [asdict(warning) for warning in self.warnings],
        }


def position_group_for(position: Optional[str]) -> str:
    if not position:
        return "CM"
    normalized = str(position).strip().lower().replace("_", " ")
    return POSITION_ALIASES.get(normalized, str(position).strip())


def build_player_candidates(
    *,
    team_id: str,
    players: Iterable[PlayerProfile],
    appearances: Iterable[HistoricalAppearance],
    player_values: Iterable[PlayerValueRecord],
    prediction_time_utc: datetime,
) -> list[PlayerCandidate]:
    prediction_time_utc = ensure_utc(prediction_time_utc)
    team_players = sorted(
        [player for player in players if player.team_id == team_id],
        key=lambda player: (player.player_name, player.player_id),
    )
    player_ids = [player.player_id for player in team_players]
    values = latest_player_values(
        player_values,
        team_id=team_id,
        player_ids=player_ids,
        prediction_time_utc=prediction_time_utc,
    )
    eligible_appearances = [
        row
        for row in appearances
        if row.team_id == team_id
        and row.player_id in set(player_ids)
        and ensure_utc(row.as_of_date) <= prediction_time_utc
        and ensure_utc(row.kickoff_at) < prediction_time_utc
    ]
    eligible_appearances.sort(
        key=lambda row: (ensure_utc(row.kickoff_at), row.match_id, row.player_id),
        reverse=True,
    )
    stats_by_player: dict[str, list[HistoricalAppearance]] = {player_id: [] for player_id in player_ids}
    for row in eligible_appearances:
        stats_by_player.setdefault(row.player_id, []).append(row)

    denominator_matches = max(1, len({row.match_id for row in eligible_appearances}))
    candidates: list[PlayerCandidate] = []
    for player in team_players:
        player_stats = stats_by_player.get(player.player_id, [])
        recent_stats = player_stats[:5]
        started_last_match = 1.0 if recent_stats and recent_stats[0].is_starter else 0.0
        starts_last_5 = sum(1 for row in recent_stats if row.is_starter)
        minutes_last_5 = sum(max(0, int(row.minutes)) for row in recent_stats)
        season_minutes = sum(max(0, int(row.minutes)) for row in player_stats)
        season_minutes_share = min(1.0, season_minutes / float(90 * denominator_matches))
        start_score = (
            0.45 * started_last_match
            + 0.25 * (starts_last_5 / 5.0)
            + 0.20 * min(1.0, minutes_last_5 / 450.0)
            + 0.10 * season_minutes_share
        )
        value = values[player.player_id]
        candidates.append(
            PlayerCandidate(
                player_id=player.player_id,
                team_id=team_id,
                player_name=player.player_name,
                primary_position=player.primary_position,
                position_group=position_group_for(player.position_group or player.primary_position),
                start_score=_finite_round(start_score),
                started_last_match=started_last_match,
                starts_last_5=starts_last_5,
                minutes_last_5=minutes_last_5,
                season_minutes_share=_finite_round(season_minutes_share),
                recent_minutes_missing=len(player_stats) == 0,
                market_value=value.market_value,
                market_value_currency=value.currency,
                market_value_as_of=value.as_of_date,
                market_value_missing=value.market_value_missing,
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
            total_start_score=_finite_round(sum(candidate.start_score for _slot, candidate in selected)),
        )
        if best is None or (
            lineup.total_start_score,
            lineup.formation,
        ) > (
            best.total_start_score,
            best.formation,
        ):
            best = lineup
    return best


def build_team_lineup(
    *,
    team_id: str,
    candidates: list[PlayerCandidate],
    confirmed_lineups: Iterable[ConfirmedLineup],
    prediction_time_utc: datetime,
) -> TeamLineup:
    warnings: list[LineupWarning] = []
    confirmed = _eligible_confirmed_lineup(
        team_id=team_id,
        candidates=candidates,
        confirmed_lineups=confirmed_lineups,
        prediction_time_utc=prediction_time_utc,
        warnings=warnings,
    )
    if confirmed is not None:
        return confirmed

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


def build_match_lineup_features(*, home: TeamLineup, away: TeamLineup) -> LineupFeatureResult:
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
    return LineupFeatureResult(
        feature_version=LINEUP_FEATURE_VERSION,
        features={key: _finite_round(value) for key, value in features.items()},
        warnings=home.warnings + away.warnings,
    )


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _eligible_confirmed_lineup(
    *,
    team_id: str,
    candidates: list[PlayerCandidate],
    confirmed_lineups: Iterable[ConfirmedLineup],
    prediction_time_utc: datetime,
    warnings: list[LineupWarning],
) -> Optional[TeamLineup]:
    prediction_time_utc = ensure_utc(prediction_time_utc)
    candidate_by_id = {candidate.player_id: candidate for candidate in candidates}
    lineups = sorted(
        [lineup for lineup in confirmed_lineups if lineup.team_id == team_id and lineup.status == "confirmed"],
        key=lambda lineup: (
            ensure_utc(lineup.as_of_date) if lineup.as_of_date else datetime.min.replace(tzinfo=timezone.utc),
            lineup.match_id,
        ),
        reverse=True,
    )
    for lineup in lineups:
        if lineup.as_of_date is None:
            warnings.append(
                LineupWarning(
                    code="rejected_post_match_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it has no publish timestamp.",
                )
            )
            continue
        if ensure_utc(lineup.as_of_date) > prediction_time_utc:
            warnings.append(
                LineupWarning(
                    code="rejected_future_confirmed_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it was published after prediction time.",
                )
            )
            continue
        starters = sorted(lineup.starters, key=lambda starter: (starter.sort_order, starter.player_id))
        if len(starters) != 11:
            warnings.append(
                LineupWarning(
                    code="incomplete_confirmed_lineup",
                    team_id=team_id,
                    message="Confirmed lineup was rejected because it does not contain exactly 11 starters.",
                )
            )
            continue
        return _aggregate_team_lineup(
            team_id=team_id,
            status="confirmed",
            formation=lineup.formation,
            starters=[
                _starter_from_confirmed(starter, team_id=team_id, candidate=candidate_by_id.get(starter.player_id))
                for starter in starters
            ],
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
        position_values[bucket] += max(0.0, float(starter.market_value))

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
        certainty = sum(starter.start_score for starter in starters) / float(len(starters))
    else:
        certainty = 0.0

    return TeamLineup(
        team_id=team_id,
        status=status,
        formation=formation,
        starters=starters,
        warnings=warnings,
        lineup_certainty=_finite_round(certainty),
        expected_xi_value=_finite_round(sum(position_values.values())),
        expected_missing_value=len(missing_value_starters),
        position_values={key: _finite_round(value) for key, value in position_values.items()},
    )


def _select_slots(candidates: list[PlayerCandidate], slots: list[str]) -> Optional[list[tuple[str, PlayerCandidate]]]:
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
                if candidate.player_id not in used and candidate.position_group in SLOT_ELIGIBILITY[slot]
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


def _candidate_rank(candidate: PlayerCandidate) -> tuple[float, float, int, int, float, str, str]:
    return (
        -candidate.start_score,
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
    )


def _starter_from_confirmed(
    starter: ConfirmedLineupStarter,
    *,
    team_id: str,
    candidate: Optional[PlayerCandidate],
) -> LineupStarter:
    return LineupStarter(
        player_id=starter.player_id,
        player_name=starter.player_name,
        team_id=team_id,
        primary_position=starter.primary_position,
        position_group=position_group_for(starter.position_group),
        assigned_position=position_group_for(starter.assigned_position),
        start_score=1.0,
        started_last_match=1.0,
        starts_last_5=candidate.starts_last_5 if candidate else 0,
        minutes_last_5=candidate.minutes_last_5 if candidate else 0,
        season_minutes_share=candidate.season_minutes_share if candidate else 0.0,
        recent_minutes_missing=False if candidate else True,
        market_value=starter.market_value if starter.market_value is not None else (candidate.market_value if candidate else None),
        market_value_currency=(
            starter.market_value_currency
            if starter.market_value_currency is not None
            else (candidate.market_value_currency if candidate else None)
        ),
        market_value_as_of=(
            starter.market_value_as_of
            if starter.market_value_as_of is not None
            else (candidate.market_value_as_of if candidate else None)
        ),
        market_value_missing=(
            starter.market_value is None and (candidate.market_value_missing if candidate else True)
        ),
    )


def _finite_round(value: float) -> float:
    if not isfinite(value):
        return 0.0
    return round(value, 6)
