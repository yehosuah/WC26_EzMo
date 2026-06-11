from __future__ import annotations

from dataclasses import asdict, dataclass
from math import isfinite
from typing import Iterable, Optional

GOAL_THREAT_FEATURE_VERSION = "goal_threat_v0"


@dataclass(frozen=True)
class FeatureWarning:
    code: str
    message: str
    severity: str = "warning"
    team_id: Optional[str] = None
    player_id: Optional[str] = None


@dataclass(frozen=True)
class GoalThreatPlayer:
    player_id: str
    team_id: str
    position_group: str
    recent_goals_per90: float = 0.0
    recent_xg_per90: Optional[float] = None
    shots_per90: float = 0.0
    minutes_probability: float = 0.0


@dataclass(frozen=True)
class PlayerGoalThreat:
    player_id: str
    team_id: str
    score: float
    missing_xg: bool


@dataclass(frozen=True)
class GoalThreatResult:
    feature_version: str
    features: dict[str, float]
    home_players: list[PlayerGoalThreat]
    away_players: list[PlayerGoalThreat]
    warnings: list[FeatureWarning]

    def to_feature_json(self) -> dict[str, object]:
        return {
            "feature_version": self.feature_version,
            "features": self.features,
            "home_players": [asdict(player) for player in self.home_players],
            "away_players": [asdict(player) for player in self.away_players],
            "warnings": [asdict(warning) for warning in self.warnings],
        }


def build_match_goal_threat_features(
    *,
    home_players: Iterable[GoalThreatPlayer],
    away_players: Iterable[GoalThreatPlayer],
) -> GoalThreatResult:
    warnings: list[FeatureWarning] = []
    home = build_player_goal_threats(home_players)
    away = build_player_goal_threats(away_players)
    home_missing = sum(1 for player in home if player.missing_xg)
    away_missing = sum(1 for player in away if player.missing_xg)
    if home_missing:
        warnings.append(
            FeatureWarning(
                code="missing_xg_goal_threat",
                team_id=home[0].team_id if home else None,
                message=f"{home_missing} home player(s) are missing xG; fallback goal-threat inputs were used.",
            )
        )
    if away_missing:
        warnings.append(
            FeatureWarning(
                code="missing_xg_goal_threat",
                team_id=away[0].team_id if away else None,
                message=f"{away_missing} away player(s) are missing xG; fallback goal-threat inputs were used.",
            )
        )
    home_top1 = _top_sum(home, 1)
    home_top3 = _top_sum(home, 3)
    away_top1 = _top_sum(away, 1)
    away_top3 = _top_sum(away, 3)
    features = {
        "home_top1_goal_threat": home_top1,
        "home_top3_goal_threat": home_top3,
        "away_top1_goal_threat": away_top1,
        "away_top3_goal_threat": away_top3,
        "goal_threat_diff": home_top3 - away_top3,
        "home_goal_threat_concentration": _concentration(home),
        "away_goal_threat_concentration": _concentration(away),
        "home_missing_goal_threat": float(home_missing),
        "away_missing_goal_threat": float(away_missing),
    }
    return GoalThreatResult(
        feature_version=GOAL_THREAT_FEATURE_VERSION,
        features={key: _finite_round(value) for key, value in features.items()},
        home_players=home,
        away_players=away,
        warnings=warnings,
    )


def build_player_goal_threats(players: Iterable[GoalThreatPlayer]) -> list[PlayerGoalThreat]:
    threats = [
        PlayerGoalThreat(
            player_id=player.player_id,
            team_id=player.team_id,
            score=goal_threat_score(player),
            missing_xg=player.recent_xg_per90 is None,
        )
        for player in players
    ]
    threats.sort(key=lambda player: (-player.score, player.player_id))
    return threats


def goal_threat_score(player: GoalThreatPlayer) -> float:
    goals = max(0.0, _finite(player.recent_goals_per90))
    shots = max(0.0, _finite(player.shots_per90))
    minutes_probability = _clamp(player.minutes_probability, 0.0, 1.0)
    if player.recent_xg_per90 is None:
        xg_component = (0.50 * goals) + (0.08 * shots)
    else:
        xg_component = max(0.0, _finite(player.recent_xg_per90))
    shot_component = min(1.5, shots / 4.0)
    score = (
        0.35 * goals
        + 0.35 * xg_component
        + 0.20 * shot_component
        + 0.10 * minutes_probability
    )
    return _finite_round(score)


def _top_sum(players: list[PlayerGoalThreat], count: int) -> float:
    return sum(player.score for player in players[:count])


def _concentration(players: list[PlayerGoalThreat]) -> float:
    total = sum(player.score for player in players)
    if total <= 0:
        return 0.0
    return max(0.0, min(1.0, players[0].score / total))


def _finite(value: float) -> float:
    if not isfinite(value):
        return 0.0
    return float(value)


def _clamp(value: float, low: float, high: float) -> float:
    if not isfinite(value):
        return low
    return min(high, max(low, float(value)))


def _finite_round(value: float) -> float:
    if not isfinite(value):
        return 0.0
    return round(value, 6)
