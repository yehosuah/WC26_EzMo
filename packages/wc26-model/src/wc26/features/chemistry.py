from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from math import log
from typing import Iterable, Optional

CHEMISTRY_FEATURE_VERSION = "chemistry_v0"
NEUTRAL_CHEMISTRY = 0.5

TACTICAL_EDGES: tuple[tuple[str, str], ...] = (
    ("GK", "CB"),
    ("CB", "CB"),
    ("CB", "FB"),
    ("CB", "DM"),
    ("DM", "CM"),
    ("CM", "AM"),
    ("FB", "Winger"),
    ("Winger", "ST"),
    ("AM", "ST"),
)

EDGE_PRIORITY = {edge: index for index, edge in enumerate(TACTICAL_EDGES)}
CENTRAL_SPINE = {"GK", "CB", "DM", "CM", "AM", "ST"}


@dataclass(frozen=True)
class FeatureWarning:
    code: str
    message: str
    severity: str = "warning"
    team_id: Optional[str] = None
    player_id: Optional[str] = None


@dataclass(frozen=True)
class LineupPlayer:
    player_id: str
    position_group: str
    assigned_position: Optional[str] = None
    side: str = "central"
    market_value: float = 0.0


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
class FormationHistory:
    team_id: str
    match_id: str
    formation: str
    kickoff_at: datetime
    as_of_date: datetime


@dataclass(frozen=True)
class PairChemistry:
    player_ids: tuple[str, str]
    edge: tuple[str, str]
    score: float
    certainty: float
    minutes_together: int
    co_starts: int
    shared_matches: int
    side: str


@dataclass(frozen=True)
class TeamChemistry:
    team_id: str
    lineup_chemistry: float
    defensive_chemistry: float
    midfield_chemistry: float
    attacking_chemistry: float
    left_side_chemistry: float
    right_side_chemistry: float
    central_spine_continuity: float
    formation_stability: float
    certainty: float
    pair_links: list[PairChemistry]
    warnings: list[FeatureWarning]

    def summary(self) -> dict[str, float]:
        return {
            "lineup_chemistry": self.lineup_chemistry,
            "defensive_chemistry": self.defensive_chemistry,
            "midfield_chemistry": self.midfield_chemistry,
            "attacking_chemistry": self.attacking_chemistry,
            "left_side_chemistry": self.left_side_chemistry,
            "right_side_chemistry": self.right_side_chemistry,
            "central_spine_continuity": self.central_spine_continuity,
            "formation_stability": self.formation_stability,
            "certainty": self.certainty,
        }


@dataclass(frozen=True)
class MatchChemistryResult:
    feature_version: str
    home: TeamChemistry
    away: TeamChemistry
    features: dict[str, float]
    warnings: list[FeatureWarning]

    def to_feature_json(self) -> dict[str, object]:
        return {
            "feature_version": self.feature_version,
            "features": self.features,
            "home": _team_to_json(self.home),
            "away": _team_to_json(self.away),
            "warnings": [asdict(warning) for warning in self.warnings],
        }


def build_match_chemistry(
    *,
    home_team_id: str,
    away_team_id: str,
    home_lineup: Iterable[LineupPlayer],
    away_lineup: Iterable[LineupPlayer],
    appearances: Iterable[HistoricalAppearance],
    formation_history: Iterable[FormationHistory],
    prediction_time_utc: datetime,
) -> MatchChemistryResult:
    prediction_time_utc = ensure_utc(prediction_time_utc)
    eligible_appearances = [
        row
        for row in appearances
        if ensure_utc(row.as_of_date) <= prediction_time_utc
        and ensure_utc(row.kickoff_at) < prediction_time_utc
    ]
    eligible_formations = [
        row
        for row in formation_history
        if ensure_utc(row.as_of_date) <= prediction_time_utc
        and ensure_utc(row.kickoff_at) < prediction_time_utc
    ]
    home = build_team_chemistry(
        team_id=home_team_id,
        lineup=home_lineup,
        appearances=eligible_appearances,
        formation_history=eligible_formations,
        prediction_time_utc=prediction_time_utc,
    )
    away = build_team_chemistry(
        team_id=away_team_id,
        lineup=away_lineup,
        appearances=eligible_appearances,
        formation_history=eligible_formations,
        prediction_time_utc=prediction_time_utc,
    )
    features = {
        "lineup_chemistry_home": home.lineup_chemistry,
        "lineup_chemistry_away": away.lineup_chemistry,
        "lineup_chemistry_diff": home.lineup_chemistry - away.lineup_chemistry,
        "defensive_chemistry_diff": home.defensive_chemistry - away.defensive_chemistry,
        "midfield_chemistry_diff": home.midfield_chemistry - away.midfield_chemistry,
        "attacking_chemistry_diff": home.attacking_chemistry - away.attacking_chemistry,
        "left_side_chemistry_diff": home.left_side_chemistry - away.left_side_chemistry,
        "right_side_chemistry_diff": home.right_side_chemistry - away.right_side_chemistry,
        "central_spine_continuity_diff": (
            home.central_spine_continuity - away.central_spine_continuity
        ),
        "formation_stability_diff": home.formation_stability - away.formation_stability,
    }
    return MatchChemistryResult(
        feature_version=CHEMISTRY_FEATURE_VERSION,
        home=home,
        away=away,
        features={key: round(value, 6) for key, value in features.items()},
        warnings=home.warnings + away.warnings,
    )


def build_team_chemistry(
    *,
    team_id: str,
    lineup: Iterable[LineupPlayer],
    appearances: Iterable[HistoricalAppearance],
    formation_history: Iterable[FormationHistory],
    prediction_time_utc: datetime,
) -> TeamChemistry:
    starters = sorted(list(lineup), key=lambda row: row.player_id)
    team_appearances = [row for row in appearances if row.team_id == team_id]
    warnings: list[FeatureWarning] = []
    links = _pair_links(
        team_id=team_id,
        starters=starters,
        appearances=team_appearances,
        prediction_time_utc=prediction_time_utc,
        warnings=warnings,
    )
    formation_stability = _formation_stability(
        team_id=team_id,
        formation_history=formation_history,
        warnings=warnings,
    )
    if not links:
        warnings.append(
            FeatureWarning(
                code="no_tactical_chemistry_edges",
                team_id=team_id,
                message="No tactical chemistry edges are available for this lineup.",
            )
        )

    if links and _mean([link.certainty for link in links]) < 0.25:
        warnings.append(
            FeatureWarning(
                code="weak_chemistry_history",
                team_id=team_id,
                message="Chemistry history is weak; scores are treated as low-certainty.",
            )
        )
    elif not links:
        warnings.append(
            FeatureWarning(
                code="weak_chemistry_history",
                team_id=team_id,
                message="Chemistry history is missing; neutral scores are treated as low-certainty.",
            )
        )

    return TeamChemistry(
        team_id=team_id,
        lineup_chemistry=_aggregate(links),
        defensive_chemistry=_aggregate(_links_for_edges(links, {("GK", "CB"), ("CB", "CB"), ("CB", "FB"), ("CB", "DM")})),
        midfield_chemistry=_aggregate(_links_for_edges(links, {("CB", "DM"), ("DM", "CM"), ("CM", "AM")})),
        attacking_chemistry=_aggregate(_links_for_edges(links, {("CM", "AM"), ("FB", "Winger"), ("Winger", "ST"), ("AM", "ST")})),
        left_side_chemistry=_aggregate([link for link in links if link.side == "left"]),
        right_side_chemistry=_aggregate([link for link in links if link.side == "right"]),
        central_spine_continuity=_aggregate(
            [link for link in links if link.edge[0] in CENTRAL_SPINE and link.edge[1] in CENTRAL_SPINE]
        ),
        formation_stability=formation_stability,
        certainty=round(_mean([link.certainty for link in links]) if links else 0.0, 6),
        pair_links=links,
        warnings=warnings,
    )


def tactical_edge(position_a: str, position_b: str) -> Optional[tuple[str, str]]:
    normalized = (position_group_for(position_a), position_group_for(position_b))
    for edge in TACTICAL_EDGES:
        if normalized == edge or normalized == (edge[1], edge[0]):
            return edge
    return None


def position_group_for(position: Optional[str]) -> str:
    if not position:
        return "CM"
    normalized = str(position).strip().lower().replace("_", " ")
    aliases = {
        "goalkeeper": "GK",
        "keeper": "GK",
        "gk": "GK",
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
        "cm": "CM",
        "midfield": "CM",
        "am": "AM",
        "cam": "AM",
        "winger": "Winger",
        "lw": "Winger",
        "rw": "Winger",
        "wide forward": "Winger",
        "st": "ST",
        "cf": "ST",
        "striker": "ST",
        "forward": "ST",
    }
    return aliases.get(normalized, str(position).strip())


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _pair_links(
    *,
    team_id: str,
    starters: list[LineupPlayer],
    appearances: list[HistoricalAppearance],
    prediction_time_utc: datetime,
    warnings: list[FeatureWarning],
) -> list[PairChemistry]:
    history_by_player_match: dict[tuple[str, str], HistoricalAppearance] = {}
    for row in sorted(appearances, key=lambda item: (item.match_id, item.player_id, item.as_of_date)):
        history_by_player_match[(row.player_id, row.match_id)] = row
    match_ids = sorted({row.match_id for row in appearances})
    links: list[PairChemistry] = []
    for index, left in enumerate(starters):
        for right in starters[index + 1 :]:
            edge = tactical_edge(left.position_group, right.position_group)
            if edge is None:
                continue
            minutes_together = 0
            co_starts = 0
            shared_matches = 0
            recentness_values: list[float] = []
            for match_id in match_ids:
                left_row = history_by_player_match.get((left.player_id, match_id))
                right_row = history_by_player_match.get((right.player_id, match_id))
                if left_row is None or right_row is None:
                    continue
                shared_minutes = min(max(0, left_row.minutes), max(0, right_row.minutes))
                if shared_minutes <= 0:
                    continue
                shared_matches += 1
                minutes_together += shared_minutes
                if left_row.is_starter and right_row.is_starter:
                    co_starts += 1
                days_old = max(0.0, (prediction_time_utc - ensure_utc(left_row.kickoff_at)).days)
                recentness_values.append(1.0 / (1.0 + days_old / 90.0))
            score, certainty = _pair_score(
                minutes_together=minutes_together,
                co_starts=co_starts,
                shared_matches=shared_matches,
                recentness=_mean(recentness_values) if recentness_values else 0.0,
            )
            if certainty < 0.2:
                warnings.append(
                    FeatureWarning(
                        code="weak_pair_history",
                        team_id=team_id,
                        message="A tactical chemistry pair has weak or missing co-start history.",
                    )
                )
            links.append(
                PairChemistry(
                    player_ids=tuple(sorted((left.player_id, right.player_id))),
                    edge=edge,
                    score=score,
                    certainty=certainty,
                    minutes_together=minutes_together,
                    co_starts=co_starts,
                    shared_matches=shared_matches,
                    side=_pair_side(left, right),
                )
            )
    links.sort(
        key=lambda link: (
            EDGE_PRIORITY[link.edge],
            link.player_ids[0],
            link.player_ids[1],
        )
    )
    return links


def _pair_score(
    *,
    minutes_together: int,
    co_starts: int,
    shared_matches: int,
    recentness: float,
) -> tuple[float, float]:
    if minutes_together <= 0 or shared_matches <= 0:
        return (NEUTRAL_CHEMISTRY, 0.0)
    minutes_component = min(1.0, minutes_together / 900.0)
    co_start_rate = co_starts / float(shared_matches)
    score = NEUTRAL_CHEMISTRY + (0.25 * minutes_component) + (0.15 * co_start_rate) + (0.10 * recentness)
    certainty = (0.6 * minutes_component) + (0.4 * min(1.0, shared_matches / 5.0))
    return (round(min(1.0, score), 6), round(min(1.0, certainty), 6))


def _pair_side(left: LineupPlayer, right: LineupPlayer) -> str:
    sides = {left.side, right.side}
    if sides == {"left"} or ("left" in sides and "right" not in sides):
        return "left"
    if sides == {"right"} or ("right" in sides and "left" not in sides):
        return "right"
    return "central"


def _formation_stability(
    *,
    team_id: str,
    formation_history: Iterable[FormationHistory],
    warnings: list[FeatureWarning],
) -> float:
    formations = [
        row.formation
        for row in sorted(
            [row for row in formation_history if row.team_id == team_id],
            key=lambda item: (ensure_utc(item.kickoff_at), item.match_id),
            reverse=True,
        )[:5]
    ]
    if not formations:
        warnings.append(
            FeatureWarning(
                code="missing_formation_history",
                team_id=team_id,
                message="Formation stability is unavailable; neutral stability is used.",
            )
        )
        return NEUTRAL_CHEMISTRY
    counts = {formation: formations.count(formation) for formation in set(formations)}
    if len(counts) == 1:
        return 1.0
    total = float(len(formations))
    entropy = -sum((count / total) * log(count / total) for count in counts.values())
    max_entropy = log(len(counts))
    if max_entropy <= 0:
        return 1.0
    return round(max(0.0, 1.0 - entropy / max_entropy), 6)


def _links_for_edges(links: list[PairChemistry], edges: set[tuple[str, str]]) -> list[PairChemistry]:
    return [link for link in links if link.edge in edges]


def _aggregate(links: list[PairChemistry]) -> float:
    if not links:
        return NEUTRAL_CHEMISTRY
    return round(_mean([link.score for link in links]), 6)


def _mean(values: Iterable[float]) -> float:
    materialized = list(values)
    if not materialized:
        return 0.0
    return sum(materialized) / float(len(materialized))


def _team_to_json(team: TeamChemistry) -> dict[str, object]:
    payload: dict[str, object] = team.summary()
    payload["team_id"] = team.team_id
    payload["pair_links"] = [asdict(link) for link in team.pair_links]
    payload["warnings"] = [asdict(warning) for warning in team.warnings]
    return payload

