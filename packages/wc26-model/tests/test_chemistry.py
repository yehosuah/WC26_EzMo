from __future__ import annotations

from datetime import datetime, timezone

import pytest

from wc26.features.chemistry import (
    FormationHistory,
    HistoricalAppearance,
    LineupPlayer,
    build_match_chemistry,
)

PREDICTION_TIME = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
PAST_KICKOFF = datetime(2026, 6, 1, 19, tzinfo=timezone.utc)
FUTURE_KICKOFF = datetime(2026, 6, 12, 19, tzinfo=timezone.utc)


def player(player_id: str, position: str, *, side: str = "central", value: float = 10.0) -> LineupPlayer:
    return LineupPlayer(
        player_id=player_id,
        position_group=position,
        assigned_position=position,
        side=side,
        market_value=value,
    )


def appearance(
    player_id: str,
    position: str,
    *,
    match_id: str = "past_match",
    team_id: str = "home",
    kickoff_at: datetime = PAST_KICKOFF,
    as_of_date: datetime = PAST_KICKOFF,
    formation: str = "4-3-3",
) -> HistoricalAppearance:
    return HistoricalAppearance(
        match_id=match_id,
        team_id=team_id,
        player_id=player_id,
        position_group=position,
        is_starter=True,
        minutes=90,
        kickoff_at=kickoff_at,
        as_of_date=as_of_date,
        formation=formation,
    )


def base_lineups() -> tuple[list[LineupPlayer], list[LineupPlayer]]:
    home = [
        player("h_gk", "GK"),
        player("h_cb1", "CB"),
        player("h_cb2", "CB"),
        player("h_fb_l", "FB", side="left"),
        player("h_fb_r", "FB", side="right"),
        player("h_dm", "DM"),
        player("h_cm", "CM"),
        player("h_am", "AM"),
        player("h_w_l", "Winger", side="left"),
        player("h_w_r", "Winger", side="right"),
        player("h_st", "ST"),
    ]
    away = [
        player("a_gk", "GK"),
        player("a_cb1", "CB"),
        player("a_cb2", "CB"),
        player("a_fb_l", "FB", side="left"),
        player("a_fb_r", "FB", side="right"),
        player("a_dm", "DM"),
        player("a_cm", "CM"),
        player("a_am", "AM"),
        player("a_w_l", "Winger", side="left"),
        player("a_w_r", "Winger", side="right"),
        player("a_st", "ST"),
    ]
    return home, away


def test_future_co_start_rows_are_excluded_from_chemistry() -> None:
    home, away = base_lineups()
    appearances = [
        appearance("h_gk", "GK", match_id="future", kickoff_at=FUTURE_KICKOFF, as_of_date=FUTURE_KICKOFF),
        appearance("h_cb1", "CB", match_id="future", kickoff_at=FUTURE_KICKOFF, as_of_date=FUTURE_KICKOFF),
    ]

    result = build_match_chemistry(
        home_team_id="home",
        away_team_id="away",
        home_lineup=home,
        away_lineup=away,
        appearances=appearances,
        formation_history=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert result.home.lineup_chemistry == pytest.approx(0.5)
    assert result.features["lineup_chemistry_home"] == pytest.approx(0.5)
    assert "weak_chemistry_history" in {warning.code for warning in result.warnings}


def test_only_tactical_edges_are_used() -> None:
    home, away = base_lineups()
    appearances = [
        appearance("h_gk", "GK"),
        appearance("h_st", "ST"),
        appearance("h_cb1", "CB"),
    ]

    result = build_match_chemistry(
        home_team_id="home",
        away_team_id="away",
        home_lineup=home,
        away_lineup=away,
        appearances=appearances,
        formation_history=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert ("GK", "ST") not in {link.edge for link in result.home.pair_links}
    assert ("GK", "CB") in {link.edge for link in result.home.pair_links}


def test_chemistry_scores_are_stable_under_player_ordering() -> None:
    home, away = base_lineups()
    appearances = [
        appearance(starter.player_id, starter.position_group)
        for starter in home
    ] + [
        appearance(starter.player_id, starter.position_group, team_id="away")
        for starter in away
    ]

    result_a = build_match_chemistry(
        home_team_id="home",
        away_team_id="away",
        home_lineup=home,
        away_lineup=away,
        appearances=appearances,
        formation_history=[],
        prediction_time_utc=PREDICTION_TIME,
    )
    result_b = build_match_chemistry(
        home_team_id="home",
        away_team_id="away",
        home_lineup=list(reversed(home)),
        away_lineup=list(reversed(away)),
        appearances=list(reversed(appearances)),
        formation_history=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert result_a.features == result_b.features
    assert [link.player_ids for link in result_a.home.pair_links] == [
        link.player_ids for link in result_b.home.pair_links
    ]


def test_missing_history_emits_uncertainty_flags_without_negative_signal() -> None:
    home, away = base_lineups()

    result = build_match_chemistry(
        home_team_id="home",
        away_team_id="away",
        home_lineup=home,
        away_lineup=away,
        appearances=[],
        formation_history=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert result.home.lineup_chemistry == pytest.approx(0.5)
    assert result.home.certainty < 0.25
    assert "weak_chemistry_history" in {warning.code for warning in result.home.warnings}
    assert result.features["lineup_chemistry_diff"] == pytest.approx(0.0)


def test_formation_stability_uses_only_prior_known_formations() -> None:
    home, away = base_lineups()
    formation_history = [
        FormationHistory("home", "m1", "4-3-3", PAST_KICKOFF, PAST_KICKOFF),
        FormationHistory("home", "m2", "4-3-3", PAST_KICKOFF, PAST_KICKOFF),
        FormationHistory("home", "future", "3-5-2", FUTURE_KICKOFF, FUTURE_KICKOFF),
        FormationHistory("away", "m3", "4-2-3-1", PAST_KICKOFF, PAST_KICKOFF),
        FormationHistory("away", "m4", "3-5-2", PAST_KICKOFF, PAST_KICKOFF),
    ]

    result = build_match_chemistry(
        home_team_id="home",
        away_team_id="away",
        home_lineup=home,
        away_lineup=away,
        appearances=[],
        formation_history=formation_history,
        prediction_time_utc=PREDICTION_TIME,
    )

    assert result.home.formation_stability == pytest.approx(1.0)
    assert result.away.formation_stability < result.home.formation_stability
    assert result.features["formation_stability_diff"] > 0
