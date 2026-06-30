from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.lineups import (
    build_match_lineup_snapshot,
    build_player_candidates,
    build_team_lineup,
    latest_player_values,
    position_group_for,
    select_expected_xi,
)
from app.models import (
    Competition,
    Lineup,
    LineupPlayer,
    Match,
    PlayerAvailabilitySnapshot,
    Player,
    PlayerMatchStat,
    PlayerRating,
    PlayerValue,
    Season,
    Team,
    TeamMembership,
)

PREDICTION_TIME = datetime(2026, 6, 10, 12, tzinfo=timezone.utc)
KICKOFF_AT = datetime(2026, 6, 20, 19, tzinfo=timezone.utc)
PAST_AS_OF = datetime(2026, 6, 4, 12, tzinfo=timezone.utc)


def seed_match_context(db: Session) -> tuple[Match, Match, Match, Team, Team]:
    competition = Competition(
        id="comp_test",
        slug="test_comp",
        name="Test Cup",
        country_code="INT",
        competition_type="international",
        team_type="national",
        has_neutral_sites=True,
    )
    season = Season(
        id="season_test_2026",
        competition_id=competition.id,
        season_key="2026",
        name="2026",
    )
    home = Team(
        id="team_home",
        slug="home",
        canonical_name="Home",
        country_code="HOM",
        team_type="national",
    )
    away = Team(
        id="team_away",
        slug="away",
        canonical_name="Away",
        country_code="AWY",
        team_type="national",
    )
    past_match = Match(
        id="match_past",
        source="test",
        source_match_id="past",
        competition_id=competition.id,
        season_id=season.id,
        home_team_id=home.id,
        away_team_id=away.id,
        kickoff_at=datetime(2026, 6, 3, 19, tzinfo=timezone.utc),
        status="final",
        home_score_ft=2,
        away_score_ft=1,
        target_wdl="H",
        is_neutral_site=True,
        venue_type="neutral",
    )
    future_match = Match(
        id="match_future_stats",
        source="test",
        source_match_id="future_stats",
        competition_id=competition.id,
        season_id=season.id,
        home_team_id=home.id,
        away_team_id=away.id,
        kickoff_at=datetime(2026, 6, 12, 19, tzinfo=timezone.utc),
        status="scheduled",
        home_score_ft=None,
        away_score_ft=None,
        target_wdl=None,
        is_neutral_site=True,
        venue_type="neutral",
    )
    target_match = Match(
        id="match_target",
        source="test",
        source_match_id="target",
        competition_id=competition.id,
        season_id=season.id,
        home_team_id=home.id,
        away_team_id=away.id,
        kickoff_at=KICKOFF_AT,
        status="scheduled",
        home_score_ft=None,
        away_score_ft=None,
        target_wdl=None,
        is_neutral_site=True,
        venue_type="neutral",
    )
    db.add_all([competition, season, home, away, past_match, future_match, target_match])
    db.flush()
    return target_match, past_match, future_match, home, away


def seed_team_players(
    db: Session,
    *,
    team_id: str,
    past_match_id: str,
    missing_value_indexes: set[int] | None = None,
    skip_stat_indexes: set[int] | None = None,
) -> list[Player]:
    missing_value_indexes = missing_value_indexes or set()
    skip_stat_indexes = skip_stat_indexes or set()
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
    players: list[Player] = []
    for index, position in enumerate(positions, start=1):
        group = position_group_for(position)
        player = Player(
            id=f"{team_id}_p{index:02d}",
            slug=f"{team_id}_p{index:02d}",
            canonical_name=f"{team_id.title()} Player {index:02d}",
            birth_date=None,
            primary_position=position,
            position_group=group,
            country_code="TST",
        )
        db.add(player)
        db.add(
            TeamMembership(
                id=f"membership_{team_id}_p{index:02d}",
                team_id=team_id,
                player_id=player.id,
                valid_from=datetime(2026, 1, 1, tzinfo=timezone.utc),
                valid_to=None,
                as_of_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
                squad_status="active",
                shirt_number=index,
            )
        )
        if index not in missing_value_indexes:
            db.add(
                PlayerValue(
                    id=f"value_{team_id}_p{index:02d}_old",
                    team_id=team_id,
                    player_id=player.id,
                    as_of_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
                    market_value=10_000_000.0 + index,
                    currency="EUR",
                    source="test",
                )
            )
        if index not in skip_stat_indexes:
            db.add(
                PlayerMatchStat(
                    id=f"stat_{past_match_id}_{team_id}_p{index:02d}",
                    match_id=past_match_id,
                    team_id=team_id,
                    player_id=player.id,
                    as_of_date=PAST_AS_OF,
                    position=position,
                    position_group=group,
                    is_starter=index <= 11,
                    minutes=90 if index <= 11 else 15,
                    source="test",
                )
            )
        players.append(player)
    db.flush()
    return players


def test_expected_xi_returns_exactly_11_starters_when_enough_eligible_players_exist(
    db_session: Session,
) -> None:
    target_match, past_match, _future_match, home, away = seed_match_context(db_session)
    seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    seed_team_players(db_session, team_id=away.id, past_match_id=past_match.id)

    lineup = build_team_lineup(
        db_session,
        match=target_match,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )

    assert lineup.status == "expected"
    assert lineup.formation in {"4-3-3", "4-2-3-1", "4-4-2", "3-4-3", "3-5-2", "5-3-2"}
    assert len(lineup.starters) == 11
    assert len({starter.player_id for starter in lineup.starters}) == 11


def test_expected_xi_is_deterministic_under_player_ordering_changes(
    db_session: Session,
) -> None:
    _target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    candidates = build_player_candidates(
        db_session,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )

    lineup_a = select_expected_xi(candidates)
    lineup_b = select_expected_xi(list(reversed(candidates)))

    assert lineup_a is not None
    assert lineup_b is not None
    assert [starter.player_id for starter in lineup_a.starters] == [
        starter.player_id for starter in lineup_b.starters
    ]


def test_confirmed_lineups_after_prediction_time_are_rejected(
    db_session: Session,
) -> None:
    target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    players = seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    lineup = Lineup(
        id="lineup_future_confirmed",
        match_id=target_match.id,
        team_id=home.id,
        status="confirmed",
        formation="4-3-3",
        as_of_date=datetime(2026, 6, 20, 18, tzinfo=timezone.utc),
        source="test",
    )
    db_session.add(lineup)
    for sort_order, player in enumerate(players[:11], start=1):
        db_session.add(
            LineupPlayer(
                id=f"future_confirmed_{player.id}",
                lineup_id=lineup.id,
                team_id=home.id,
                player_id=player.id,
                is_starter=True,
                position=player.primary_position,
                position_group=player.position_group,
                sort_order=sort_order,
                minutes=None,
            )
        )
    db_session.flush()

    result = build_team_lineup(
        db_session,
        match=target_match,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )

    assert result.status == "expected"
    assert "rejected_future_confirmed_lineup" in {warning.code for warning in result.warnings}


def test_confirmed_lineups_after_kickoff_are_rejected_when_earlier_lineup_exists(
    db_session: Session,
) -> None:
    target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    players = seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    pre_kickoff = Lineup(
        id="lineup_pre_kickoff_confirmed",
        match_id=target_match.id,
        team_id=home.id,
        status="confirmed",
        formation="4-3-3",
        as_of_date=datetime(2026, 6, 20, 18, tzinfo=timezone.utc),
        source="test",
    )
    post_kickoff = Lineup(
        id="lineup_post_kickoff_proxy",
        match_id=target_match.id,
        team_id=home.id,
        status="confirmed",
        formation="3-4-3",
        as_of_date=datetime(2026, 6, 20, 22, tzinfo=timezone.utc),
        source="test",
    )
    db_session.add_all([pre_kickoff, post_kickoff])
    for lineup in (pre_kickoff, post_kickoff):
        for sort_order, player in enumerate(players[:11], start=1):
            db_session.add(
                LineupPlayer(
                    id=f"{lineup.id}_{player.id}",
                    lineup_id=lineup.id,
                    team_id=home.id,
                    player_id=player.id,
                    is_starter=True,
                    position=player.primary_position,
                    position_group=player.position_group,
                    sort_order=sort_order,
                    minutes=None,
                )
            )
    db_session.flush()

    result = build_team_lineup(
        db_session,
        match=target_match,
        team_id=home.id,
        prediction_time_utc=datetime(2026, 6, 21, 12, tzinfo=timezone.utc),
    )

    assert result.status == "confirmed"
    assert result.formation == "4-3-3"
    assert "rejected_post_kickoff_confirmed_lineup" in {
        warning.code for warning in result.warnings
    }


def test_player_values_use_latest_as_of_date_not_after_prediction_time(
    db_session: Session,
) -> None:
    _target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    players = seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    db_session.add(
        PlayerValue(
            id="value_future_should_not_leak",
            team_id=home.id,
            player_id=players[0].id,
            as_of_date=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
            market_value=999_000_000.0,
            currency="EUR",
            source="test",
        )
    )
    db_session.flush()

    values = latest_player_values(
        db_session,
        team_id=home.id,
        player_ids=[players[0].id],
        prediction_time_utc=PREDICTION_TIME,
    )

    assert values[players[0].id].market_value == 10_000_001.0


def test_missing_player_values_emit_missingness_flags(db_session: Session) -> None:
    target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    seed_team_players(
        db_session,
        team_id=home.id,
        past_match_id=past_match.id,
        missing_value_indexes={1},
    )

    lineup = build_team_lineup(
        db_session,
        match=target_match,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )

    assert lineup.expected_missing_value == 1
    assert "missing_player_values" in {warning.code for warning in lineup.warnings}
    assert any(starter.market_value_missing for starter in lineup.starters)


def test_expected_xi_uses_as_of_player_rating_projection_and_availability(
    db_session: Session,
) -> None:
    target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    players = seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    db_session.add(
        PlayerRating(
            id="rating_projected_available_player",
            player_id=players[10].id,
            team_id=home.id,
            as_of_date=datetime(2026, 6, 8, 12, tzinfo=timezone.utc),
            rating_type="roster_quality",
            rating_value=84.25,
            uncertainty=3.5,
            source="test_roster_feed",
            model_version="roster_quality_v0",
            metadata_json={
                "projected_xi_probability": 0.92,
                "availability_status": "available",
                "club_minutes_90d": 810,
            },
        )
    )
    db_session.add(
        PlayerRating(
            id="rating_future_should_not_leak",
            player_id=players[10].id,
            team_id=home.id,
            as_of_date=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
            rating_type="roster_quality",
            rating_value=99.0,
            uncertainty=1.0,
            source="future_feed",
            model_version="future",
            metadata_json={
                "projected_xi_probability": 1.0,
                "availability_status": "available",
                "club_minutes_90d": 900,
            },
        )
    )
    db_session.flush()

    lineup = build_team_lineup(
        db_session,
        match=target_match,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )
    starter = next(starter for starter in lineup.starters if starter.player_id == players[10].id)

    assert starter.player_rating == 84.25
    assert starter.player_rating_uncertainty == 3.5
    assert starter.player_rating_source == "test_roster_feed"
    assert starter.projected_xi_probability == 0.92
    assert starter.availability_status == "available"
    assert starter.club_minutes_90d == 810


@pytest.mark.parametrize(
    ("snapshot_status", "expected_multiplier"),
    [
        ("doubtful", 0.35),
        ("injured", 0.0),
        ("suspended", 0.0),
    ],
)
def test_expected_xi_uses_fresh_availability_snapshot_before_rating_metadata(
    db_session: Session,
    snapshot_status: str,
    expected_multiplier: float,
) -> None:
    target_match, past_match, _future_match, home, _away = seed_match_context(db_session)
    players = seed_team_players(db_session, team_id=home.id, past_match_id=past_match.id)
    player = players[10]
    db_session.add(
        PlayerRating(
            id=f"rating_snapshot_override_{snapshot_status}",
            player_id=player.id,
            team_id=home.id,
            as_of_date=PREDICTION_TIME - timedelta(hours=1),
            rating_type="roster_quality",
            rating_value=90.0,
            uncertainty=2.0,
            source="test_roster_feed",
            model_version="roster_quality_v0",
            metadata_json={
                "projected_xi_probability": 1.0,
                "availability_status": "available",
            },
        )
    )
    db_session.add(
        PlayerAvailabilitySnapshot(
            id=f"availability_snapshot_override_{snapshot_status}",
            match_id=target_match.id,
            team_id=home.id,
            player_id=player.id,
            status=snapshot_status,
            reason=f"provider reports {snapshot_status}",
            severity=snapshot_status,
            expected_return_at=None,
            source="provider_matchday_availability",
            source_type="provider",
            source_record_id=f"{target_match.id}-{player.id}-{snapshot_status}",
            as_of=PREDICTION_TIME - timedelta(minutes=15),
            confidence=0.95,
            metadata_json={},
            imported_at=PREDICTION_TIME - timedelta(minutes=14),
        )
    )
    db_session.flush()

    candidates = build_player_candidates(
        db_session,
        match=target_match,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )
    candidate = next(candidate for candidate in candidates if candidate.player_id == player.id)

    assert candidate.availability_status == snapshot_status
    assert candidate.start_score == pytest.approx(round(0.88 * expected_multiplier, 6))

    if expected_multiplier == 0.0:
        lineup = build_team_lineup(
            db_session,
            match=target_match,
            team_id=home.id,
            prediction_time_utc=PREDICTION_TIME,
        )
        assert player.id not in {starter.player_id for starter in lineup.starters}


def test_lineup_features_do_not_include_future_player_stat_rows(db_session: Session) -> None:
    target_match, past_match, future_match, home, away = seed_match_context(db_session)
    players = seed_team_players(
        db_session,
        team_id=home.id,
        past_match_id=past_match.id,
        skip_stat_indexes={15},
    )
    seed_team_players(db_session, team_id=away.id, past_match_id=past_match.id)
    db_session.add(
        PlayerMatchStat(
            id="future_stat_should_not_leak",
            match_id=future_match.id,
            team_id=home.id,
            player_id=players[14].id,
            as_of_date=datetime(2026, 6, 9, 12, tzinfo=timezone.utc),
            position="ST",
            position_group="ST",
            is_starter=True,
            minutes=90,
            source="test",
        )
    )
    db_session.flush()

    candidates = build_player_candidates(
        db_session,
        team_id=home.id,
        prediction_time_utc=PREDICTION_TIME,
    )
    future_stat_candidate = next(candidate for candidate in candidates if candidate.player_id == players[14].id)

    assert future_stat_candidate.minutes_last_5 == 0
    assert future_stat_candidate.recent_minutes_missing is True

    snapshot = build_match_lineup_snapshot(
        db_session,
        match=target_match,
        match_prediction_id="pred_test",
        prediction_time_utc=PREDICTION_TIME,
    )

    assert snapshot.features["expected_xi_value_home"] > 0
    assert "lineup_certainty_diff" in snapshot.features
    assert snapshot.home.status == "expected"
