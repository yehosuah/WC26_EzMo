from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TeamStandingState:
    team_id: str
    points: float
    goal_difference: float
    goals_for: float
    fair_play_points: float = 0.0


@dataclass(frozen=True)
class KnockoutAssumptions:
    extra_time_home_advancement: float = 0.52
    extra_time_away_advancement: float = 0.48
    penalty_home_advancement: float = 0.50
    penalty_away_advancement: float = 0.50
    extra_time_resolution_rate: float = 0.35

    def to_json(self) -> dict[str, float | str]:
        return {
            "target": "90_minute_regulation_wdl",
            "knockout_draw_policy": "extra_time_then_penalties",
            "extra_time_home_advancement": self.extra_time_home_advancement,
            "extra_time_away_advancement": self.extra_time_away_advancement,
            "penalty_home_advancement": self.penalty_home_advancement,
            "penalty_away_advancement": self.penalty_away_advancement,
            "extra_time_resolution_rate": self.extra_time_resolution_rate,
        }


def rank_group_standings(rows: list[TeamStandingState]) -> list[TeamStandingState]:
    # FIFA-style first-order group ranking: points, goal difference, goals for,
    # then fair-play and stable team id. Head-to-head can be layered on top when
    # group-specific pair records are persisted.
    return sorted(
        rows,
        key=lambda row: (
            -row.points,
            -row.goal_difference,
            -row.goals_for,
            row.fair_play_points,
            row.team_id,
        ),
    )


def knockout_advancement_probabilities(
    *,
    p_home_90: float,
    p_draw_90: float,
    p_away_90: float,
    assumptions: KnockoutAssumptions | None = None,
) -> dict[str, float]:
    assumptions = assumptions or KnockoutAssumptions()
    extra_time_draw_share = p_draw_90 * assumptions.extra_time_resolution_rate
    penalty_share = p_draw_90 - extra_time_draw_share
    home = (
        p_home_90
        + extra_time_draw_share * assumptions.extra_time_home_advancement
        + penalty_share * assumptions.penalty_home_advancement
    )
    away = (
        p_away_90
        + extra_time_draw_share * assumptions.extra_time_away_advancement
        + penalty_share * assumptions.penalty_away_advancement
    )
    total = home + away
    if total <= 0:
        return {"home_advancement": 0.5, "away_advancement": 0.5}
    return {
        "home_advancement": round(home / total, 6),
        "away_advancement": round(away / total, 6),
    }


def expected_group_state(
    *,
    team_id: str,
    completed_points: int,
    completed_goal_difference: int,
    completed_goals_for: int,
    upcoming: list[dict[str, float | str]],
) -> TeamStandingState:
    expected_points = float(completed_points)
    expected_goal_difference = float(completed_goal_difference)
    expected_goals_for = float(completed_goals_for)
    for match in upcoming:
        side = str(match["side"])
        p_home = float(match["p_home"])
        p_draw = float(match["p_draw"])
        p_away = float(match["p_away"])
        if side == "home":
            expected_points += 3 * p_home + p_draw
            expected_goal_difference += p_home - p_away
            expected_goals_for += 1.4 * p_home + 0.9 * p_draw + 0.7 * p_away
        else:
            expected_points += 3 * p_away + p_draw
            expected_goal_difference += p_away - p_home
            expected_goals_for += 1.4 * p_away + 0.9 * p_draw + 0.7 * p_home
    return TeamStandingState(
        team_id=team_id,
        points=round(expected_points, 6),
        goal_difference=round(expected_goal_difference, 6),
        goals_for=round(expected_goals_for, 6),
    )
