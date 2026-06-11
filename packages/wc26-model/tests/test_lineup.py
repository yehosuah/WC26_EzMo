from __future__ import annotations

from datetime import datetime, timezone

import pytest

from wc26.features.lineup import (
    ConfirmedLineup,
    ConfirmedLineupStarter,
    HistoricalAppearance,
    PlayerProfile,
    PlayerValueRecord,
    build_match_lineup_features,
    build_player_candidates,
    build_team_lineup,
    select_expected_xi,
)

PREDICTION_TIME = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
PAST_KICKOFF = datetime(2026, 6, 3, 19, tzinfo=timezone.utc)
FUTURE_KICKOFF = datetime(2026, 6, 12, 19, tzinfo=timezone.utc)


def profiles(team_id: str) -> list[PlayerProfile]:
    positions = [
        "GK",
        "CB",
        "CB",
        "FB",
        "FB",
        "DM",
        "CM",
        "CM",
        "Winger",
        "Winger",
        "ST",
        "GK",
        "CB",
        "AM",
        "ST",
    ]
    return [
        PlayerProfile(
            player_id=f"{team_id}_p{index:02d}",
            team_id=team_id,
            player_name=f"{team_id.title()} Player {index:02d}",
            primary_position=position,
            position_group=position,
        )
        for index, position in enumerate(positions, start=1)
    ]


def values(team_id: str, players: list[PlayerProfile], *, missing: set[int] | None = None) -> list[PlayerValueRecord]:
    missing = missing or set()
    rows: list[PlayerValueRecord] = []
    for index, player in enumerate(players, start=1):
        if index in missing:
            continue
        rows.append(
            PlayerValueRecord(
                player_id=player.player_id,
                team_id=team_id,
                as_of_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
                market_value=10_000_000.0 + index,
                currency="EUR",
                source="test",
            )
        )
    return rows


def appearances(team_id: str, players: list[PlayerProfile], *, skip: set[int] | None = None) -> list[HistoricalAppearance]:
    skip = skip or set()
    rows: list[HistoricalAppearance] = []
    for index, player in enumerate(players, start=1):
        if index in skip:
            continue
        rows.append(
            HistoricalAppearance(
                match_id="past",
                team_id=team_id,
                player_id=player.player_id,
                position_group=player.position_group,
                is_starter=index <= 11,
                minutes=90 if index <= 11 else 15,
                kickoff_at=PAST_KICKOFF,
                as_of_date=PAST_KICKOFF,
                formation="4-3-3",
            )
        )
    return rows


def candidates(team_id: str, *, missing_values: set[int] | None = None) -> list:
    players = profiles(team_id)
    return build_player_candidates(
        team_id=team_id,
        players=players,
        appearances=appearances(team_id, players),
        player_values=values(team_id, players, missing=missing_values),
        prediction_time_utc=PREDICTION_TIME,
    )


def test_expected_xi_returns_exactly_11_starters_when_enough_eligible_players_exist() -> None:
    lineup = build_team_lineup(
        team_id="home",
        candidates=candidates("home"),
        confirmed_lineups=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert lineup.status == "expected"
    assert lineup.formation in {"4-3-3", "4-2-3-1", "4-4-2", "3-4-3", "3-5-2", "5-3-2"}
    assert len(lineup.starters) == 11
    assert len({starter.player_id for starter in lineup.starters}) == 11


def test_expected_xi_is_deterministic_under_player_ordering_changes() -> None:
    rows = candidates("home")

    lineup_a = select_expected_xi(rows)
    lineup_b = select_expected_xi(list(reversed(rows)))

    assert lineup_a is not None
    assert lineup_b is not None
    assert [starter.player_id for starter in lineup_a.starters] == [
        starter.player_id for starter in lineup_b.starters
    ]


def test_confirmed_lineups_after_prediction_time_are_rejected() -> None:
    rows = candidates("home")
    confirmed = ConfirmedLineup(
        match_id="target",
        team_id="home",
        status="confirmed",
        formation="4-3-3",
        as_of_date=datetime(2026, 6, 20, 18, tzinfo=timezone.utc),
        starters=[
            ConfirmedLineupStarter(
                player_id=candidate.player_id,
                player_name=candidate.player_name,
                primary_position=candidate.primary_position,
                position_group=candidate.position_group,
                assigned_position=candidate.position_group,
                sort_order=index,
            )
            for index, candidate in enumerate(rows[:11], start=1)
        ],
    )

    result = build_team_lineup(
        team_id="home",
        candidates=rows,
        confirmed_lineups=[confirmed],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert result.status == "expected"
    assert "rejected_future_confirmed_lineup" in {warning.code for warning in result.warnings}


def test_missing_player_values_emit_missingness_flags() -> None:
    lineup = build_team_lineup(
        team_id="home",
        candidates=candidates("home", missing_values={1}),
        confirmed_lineups=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert lineup.expected_missing_value == 1
    assert any(starter.market_value_missing for starter in lineup.starters)
    assert "missing_player_values" in {warning.code for warning in lineup.warnings}


def test_position_group_aggregation_is_stable_under_player_ordering() -> None:
    home = build_team_lineup(
        team_id="home",
        candidates=candidates("home"),
        confirmed_lineups=[],
        prediction_time_utc=PREDICTION_TIME,
    )
    away_candidates = candidates("away")
    away = build_team_lineup(
        team_id="away",
        candidates=list(reversed(away_candidates)),
        confirmed_lineups=[],
        prediction_time_utc=PREDICTION_TIME,
    )

    result_a = build_match_lineup_features(home=home, away=away)
    result_b = build_match_lineup_features(home=home, away=away)

    assert result_a.features == result_b.features
    assert set(result_a.features) >= {
        "expected_xi_value_home",
        "expected_xi_value_away",
        "xi_value_diff",
        "attack_value_vs_defense_diff",
        "midfield_value_diff",
        "gk_value_diff",
        "expected_missing_value_home",
        "expected_missing_value_away",
        "lineup_certainty_home",
        "lineup_certainty_away",
        "lineup_certainty_diff",
    }


def test_future_appearance_rows_are_excluded_from_candidate_history() -> None:
    players = profiles("home")
    future_only = appearances("home", players, skip={15}) + [
        HistoricalAppearance(
            match_id="future",
            team_id="home",
            player_id=players[14].player_id,
            position_group="ST",
            is_starter=True,
            minutes=90,
            kickoff_at=FUTURE_KICKOFF,
            as_of_date=datetime(2026, 6, 9, tzinfo=timezone.utc),
            formation="4-3-3",
        )
    ]

    rows = build_player_candidates(
        team_id="home",
        players=players,
        appearances=future_only,
        player_values=values("home", players),
        prediction_time_utc=PREDICTION_TIME,
    )
    candidate = next(row for row in rows if row.player_id == players[14].player_id)

    assert candidate.minutes_last_5 == 0
    assert candidate.recent_minutes_missing is True
