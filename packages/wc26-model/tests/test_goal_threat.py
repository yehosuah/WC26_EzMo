from __future__ import annotations

from math import isfinite

import pytest

from wc26.features.goal_threat import GoalThreatPlayer, build_match_goal_threat_features


def player(player_id: str, *, xg: float | None, goals: float, shots: float, minutes_probability: float) -> GoalThreatPlayer:
    return GoalThreatPlayer(
        player_id=player_id,
        team_id="team",
        position_group="ST",
        recent_goals_per90=goals,
        recent_xg_per90=xg,
        shots_per90=shots,
        minutes_probability=minutes_probability,
    )


def test_goal_threat_features_are_valid_and_deterministic() -> None:
    home = [
        player("h1", xg=0.6, goals=0.5, shots=3.0, minutes_probability=0.9),
        player("h2", xg=0.3, goals=0.2, shots=2.0, minutes_probability=0.8),
        player("h3", xg=0.1, goals=0.1, shots=1.0, minutes_probability=0.7),
    ]
    away = [
        player("a1", xg=0.2, goals=0.2, shots=1.5, minutes_probability=0.9),
        player("a2", xg=0.1, goals=0.1, shots=1.0, minutes_probability=0.8),
        player("a3", xg=0.05, goals=0.0, shots=0.7, minutes_probability=0.6),
    ]

    result_a = build_match_goal_threat_features(home_players=home, away_players=away)
    result_b = build_match_goal_threat_features(home_players=list(reversed(home)), away_players=list(reversed(away)))

    assert result_a.features == result_b.features
    assert result_a.features["home_top1_goal_threat"] > result_a.features["away_top1_goal_threat"]
    assert 0.0 <= result_a.features["home_goal_threat_concentration"] <= 1.0
    assert all(isfinite(value) for value in result_a.features.values())


def test_missing_xg_uses_fallback_and_emits_missingness_flag() -> None:
    result = build_match_goal_threat_features(
        home_players=[
            player("h1", xg=None, goals=0.4, shots=3.0, minutes_probability=0.9),
            player("h2", xg=None, goals=0.1, shots=1.0, minutes_probability=0.7),
        ],
        away_players=[
            player("a1", xg=0.2, goals=0.1, shots=1.0, minutes_probability=0.8),
        ],
    )

    assert result.features["home_top1_goal_threat"] > 0.0
    assert result.features["home_missing_goal_threat"] == pytest.approx(2.0)
    assert "missing_xg_goal_threat" in {warning.code for warning in result.warnings}


def test_goal_threat_result_contains_all_required_stage7_fields() -> None:
    result = build_match_goal_threat_features(
        home_players=[player("h1", xg=0.4, goals=0.3, shots=2.0, minutes_probability=0.9)],
        away_players=[player("a1", xg=0.2, goals=0.1, shots=1.0, minutes_probability=0.8)],
    )

    assert set(result.features) == {
        "home_top1_goal_threat",
        "home_top3_goal_threat",
        "away_top1_goal_threat",
        "away_top3_goal_threat",
        "goal_threat_diff",
        "home_goal_threat_concentration",
        "away_goal_threat_concentration",
        "home_missing_goal_threat",
        "away_missing_goal_threat",
    }
