from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite, log1p
from typing import Optional

MATCHUP_FEATURE_VERSION = "matchup_v0"


@dataclass(frozen=True)
class FeatureWarning:
    code: str
    message: str
    severity: str = "warning"
    team_id: Optional[str] = None


@dataclass(frozen=True)
class MatchupPlayer:
    player_id: str
    position_group: str
    side: str = "central"
    market_value: float = 0.0
    aerial_score: float = 0.0
    set_piece_score: float = 0.0
    transition_score: float = 0.0
    pressing_score: float = 0.0
    shot_stopping_score: float = 0.0


@dataclass(frozen=True)
class TeamMatchupProfile:
    team_id: str
    players: list[MatchupPlayer]
    chemistry: dict[str, float]


@dataclass(frozen=True)
class MatchupResult:
    feature_version: str
    features: dict[str, float]
    explanations: dict[str, dict[str, float]]
    warnings: list[FeatureWarning]

    def to_feature_json(self) -> dict[str, object]:
        return {
            "feature_version": self.feature_version,
            "features": self.features,
            "explanations": self.explanations,
            "warnings": [asdict(warning) for warning in self.warnings],
        }


def build_matchup_features(home: TeamMatchupProfile, away: TeamMatchupProfile) -> MatchupResult:
    home_players = sorted(home.players, key=lambda player: player.player_id)
    away_players = sorted(away.players, key=lambda player: player.player_id)
    warnings: list[FeatureWarning] = []
    home_perspective = {
        "left_attack_vs_right_defense": _attack_quality(home_players, "left")
        - _defense_quality(away_players, "right"),
        "right_attack_vs_left_defense": _attack_quality(home_players, "right")
        - _defense_quality(away_players, "left"),
        "central_attack_vs_central_defense": _attack_quality(home_players, "central")
        - _defense_quality(away_players, "central"),
        "aerial_threat_vs_defense": _aerial_attack(home_players) - _aerial_defense(away_players),
        "set_piece_threat_vs_weakness": _set_piece(home_players) - _set_piece_defense(away_players),
        "transition_attack_vs_defense": _transition(home_players) - _transition_defense(away_players),
    }
    away_perspective = {
        "left_attack_vs_right_defense": _attack_quality(away_players, "left")
        - _defense_quality(home_players, "right"),
        "right_attack_vs_left_defense": _attack_quality(away_players, "right")
        - _defense_quality(home_players, "left"),
        "central_attack_vs_central_defense": _attack_quality(away_players, "central")
        - _defense_quality(home_players, "central"),
        "aerial_threat_vs_defense": _aerial_attack(away_players) - _aerial_defense(home_players),
        "set_piece_threat_vs_weakness": _set_piece(away_players) - _set_piece_defense(home_players),
        "transition_attack_vs_defense": _transition(away_players) - _transition_defense(home_players),
    }

    if _style_total(home_players) == 0.0 or _style_total(away_players) == 0.0:
        warnings.append(
            FeatureWarning(
                code="missing_style_matchup_data",
                message="Style-specific matchup inputs are missing; neutral style matchup values are used.",
            )
        )

    left_side_matchup = (
        home_perspective["left_attack_vs_right_defense"]
        - away_perspective["right_attack_vs_left_defense"]
    )
    right_side_matchup = (
        home_perspective["right_attack_vs_left_defense"]
        - away_perspective["left_attack_vs_right_defense"]
    )
    central_matchup = (
        home_perspective["central_attack_vs_central_defense"]
        - away_perspective["central_attack_vs_central_defense"]
    )
    aerial_matchup = (
        home_perspective["aerial_threat_vs_defense"]
        - away_perspective["aerial_threat_vs_defense"]
    )
    set_piece_matchup = (
        home_perspective["set_piece_threat_vs_weakness"]
        - away_perspective["set_piece_threat_vs_weakness"]
    )
    transition_matchup = (
        home_perspective["transition_attack_vs_defense"]
        - away_perspective["transition_attack_vs_defense"]
    )
    chemistry_matchup_diff = _chemistry_total(home.chemistry) - _chemistry_total(away.chemistry)
    attack_vs_defense_value_diff = (
        _attack_quality(home_players, None)
        - _defense_quality(away_players, None)
        - _attack_quality(away_players, None)
        + _defense_quality(home_players, None)
    )
    midfield_control_diff = (
        _midfield_quality(home_players)
        - _midfield_quality(away_players)
        + _chemistry_value(home.chemistry, "midfield_chemistry")
        - _chemistry_value(away.chemistry, "midfield_chemistry")
    )
    gk_shot_stopping_diff = _gk_shot_stopping(home_players) - _gk_shot_stopping(away_players)

    features = {
        "left_side_matchup": left_side_matchup,
        "right_side_matchup": right_side_matchup,
        "central_matchup": central_matchup,
        "aerial_matchup": aerial_matchup,
        "set_piece_matchup": set_piece_matchup,
        "transition_matchup": transition_matchup,
        "zone_matchup_diff": _average([left_side_matchup, right_side_matchup, central_matchup]),
        "style_matchup_diff": _average([aerial_matchup, set_piece_matchup, transition_matchup]),
        "chemistry_matchup_diff": chemistry_matchup_diff,
        "attack_vs_defense_value_diff": attack_vs_defense_value_diff,
        "midfield_control_diff": midfield_control_diff,
        "gk_shot_stopping_diff": gk_shot_stopping_diff,
    }
    normalized = {key: _finite_round(value) for key, value in features.items()}
    return MatchupResult(
        feature_version=MATCHUP_FEATURE_VERSION,
        features=normalized,
        explanations={
            "home_perspective": {key: _finite_round(value) for key, value in home_perspective.items()},
            "away_perspective": {key: _finite_round(value) for key, value in away_perspective.items()},
        },
        warnings=warnings,
    )


def _players(players: list[MatchupPlayer], positions: set[str], side: Optional[str]) -> list[MatchupPlayer]:
    return [
        player
        for player in players
        if player.position_group in positions and (side is None or player.side == side or player.side == "central")
    ]


def _attack_quality(players: list[MatchupPlayer], side: Optional[str]) -> float:
    positions = {"Winger", "ST", "AM", "FB"} if side in {"left", "right"} else {"Winger", "ST", "AM", "CM"}
    return _value_quality(_players(players, positions, side))


def _defense_quality(players: list[MatchupPlayer], side: Optional[str]) -> float:
    positions = {"FB", "CB", "DM"} if side in {"left", "right"} else {"GK", "CB", "DM", "CM"}
    return _value_quality(_players(players, positions, side))


def _midfield_quality(players: list[MatchupPlayer]) -> float:
    return _value_quality(_players(players, {"DM", "CM", "AM"}, None))


def _value_quality(players: list[MatchupPlayer]) -> float:
    if not players:
        return 0.0
    return _average([log1p(max(0.0, player.market_value)) for player in players])


def _aerial_attack(players: list[MatchupPlayer]) -> float:
    return _average([player.aerial_score for player in _players(players, {"ST", "CB", "Winger"}, None)])


def _aerial_defense(players: list[MatchupPlayer]) -> float:
    return _average([player.aerial_score for player in _players(players, {"GK", "CB", "DM"}, None)])


def _set_piece(players: list[MatchupPlayer]) -> float:
    return _average([player.set_piece_score for player in players])


def _set_piece_defense(players: list[MatchupPlayer]) -> float:
    return _average([player.aerial_score + player.shot_stopping_score for player in _players(players, {"GK", "CB", "DM"}, None)])


def _transition(players: list[MatchupPlayer]) -> float:
    return _average([player.transition_score for player in _players(players, {"FB", "Winger", "AM", "ST"}, None)])


def _transition_defense(players: list[MatchupPlayer]) -> float:
    return _average([player.pressing_score for player in _players(players, {"DM", "CM", "CB", "FB"}, None)])


def _gk_shot_stopping(players: list[MatchupPlayer]) -> float:
    return _average([player.shot_stopping_score for player in _players(players, {"GK"}, None)])


def _style_total(players: list[MatchupPlayer]) -> float:
    return sum(
        abs(player.aerial_score)
        + abs(player.set_piece_score)
        + abs(player.transition_score)
        + abs(player.pressing_score)
        + abs(player.shot_stopping_score)
        for player in players
    )


def _chemistry_total(values: dict[str, float]) -> float:
    keys = [
        "lineup_chemistry",
        "defensive_chemistry",
        "midfield_chemistry",
        "attacking_chemistry",
        "central_spine_continuity",
    ]
    return _average([_chemistry_value(values, key) for key in keys])


def _chemistry_value(values: dict[str, float], key: str) -> float:
    return float(values.get(key, 0.5))


def _average(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / float(len(values))


def _finite_round(value: float) -> float:
    if not isfinite(value):
        return 0.0
    return round(value, 6)

