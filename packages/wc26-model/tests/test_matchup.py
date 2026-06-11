from __future__ import annotations

import math

import pytest

from wc26.features.matchup import MatchupPlayer, TeamMatchupProfile, build_matchup_features


def profile(team_id: str, multiplier: float) -> TeamMatchupProfile:
    return TeamMatchupProfile(
        team_id=team_id,
        players=[
            MatchupPlayer(f"{team_id}_gk", "GK", market_value=8 * multiplier, shot_stopping_score=0.7 * multiplier),
            MatchupPlayer(f"{team_id}_cb1", "CB", side="left", market_value=12 * multiplier, aerial_score=0.6 * multiplier),
            MatchupPlayer(f"{team_id}_cb2", "CB", side="right", market_value=11 * multiplier, aerial_score=0.5 * multiplier),
            MatchupPlayer(f"{team_id}_fb_l", "FB", side="left", market_value=9 * multiplier, transition_score=0.4 * multiplier),
            MatchupPlayer(f"{team_id}_fb_r", "FB", side="right", market_value=10 * multiplier, transition_score=0.3 * multiplier),
            MatchupPlayer(f"{team_id}_dm", "DM", market_value=10 * multiplier, pressing_score=0.4 * multiplier),
            MatchupPlayer(f"{team_id}_cm", "CM", market_value=13 * multiplier, pressing_score=0.5 * multiplier),
            MatchupPlayer(f"{team_id}_am", "AM", market_value=14 * multiplier, transition_score=0.5 * multiplier),
            MatchupPlayer(f"{team_id}_w_l", "Winger", side="left", market_value=16 * multiplier, transition_score=0.7 * multiplier),
            MatchupPlayer(f"{team_id}_w_r", "Winger", side="right", market_value=15 * multiplier, transition_score=0.6 * multiplier),
            MatchupPlayer(f"{team_id}_st", "ST", market_value=18 * multiplier, aerial_score=0.8 * multiplier, set_piece_score=0.7 * multiplier),
        ],
        chemistry={
            "lineup_chemistry": 0.65 * multiplier,
            "defensive_chemistry": 0.62 * multiplier,
            "midfield_chemistry": 0.61 * multiplier,
            "attacking_chemistry": 0.66 * multiplier,
            "central_spine_continuity": 0.64 * multiplier,
        },
    )


def test_matchup_features_are_symmetric_and_debuggable() -> None:
    home = profile("home", 1.2)
    away = profile("away", 0.9)

    result = build_matchup_features(home, away)
    swapped = build_matchup_features(away, home)

    assert result.features["zone_matchup_diff"] == pytest.approx(-swapped.features["zone_matchup_diff"])
    assert result.features["style_matchup_diff"] == pytest.approx(-swapped.features["style_matchup_diff"])
    assert result.features["chemistry_matchup_diff"] == pytest.approx(-swapped.features["chemistry_matchup_diff"])
    assert result.features["left_side_matchup"] == pytest.approx(-swapped.features["right_side_matchup"])
    assert result.features["right_side_matchup"] == pytest.approx(-swapped.features["left_side_matchup"])
    assert "home_perspective" in result.explanations
    assert "away_perspective" in result.explanations


def test_matchup_features_are_finite_and_row_order_independent() -> None:
    home = profile("home", 1.1)
    away = profile("away", 1.0)

    result_a = build_matchup_features(home, away)
    result_b = build_matchup_features(
        TeamMatchupProfile(home.team_id, list(reversed(home.players)), home.chemistry),
        TeamMatchupProfile(away.team_id, list(reversed(away.players)), away.chemistry),
    )

    assert result_a.features == result_b.features
    assert all(math.isfinite(value) for value in result_a.features.values())


def test_missing_style_data_returns_neutral_features_with_warnings() -> None:
    home = TeamMatchupProfile(
        team_id="home",
        players=[MatchupPlayer("h_gk", "GK"), MatchupPlayer("h_st", "ST")],
        chemistry={},
    )
    away = TeamMatchupProfile(
        team_id="away",
        players=[MatchupPlayer("a_gk", "GK"), MatchupPlayer("a_st", "ST")],
        chemistry={},
    )

    result = build_matchup_features(home, away)

    assert result.features["set_piece_matchup"] == pytest.approx(0.0)
    assert result.features["transition_matchup"] == pytest.approx(0.0)
    assert "missing_style_matchup_data" in {warning.code for warning in result.warnings}
