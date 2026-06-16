from datetime import datetime, timezone
from pathlib import Path
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.worldcup import build_worldcup_2026_payload, seed_worldcup_2026
from app.jobs.backfill import backfill_historical_scored_predictions
from app.jobs.recalibrate import fit_rolling_calibrator
from app.models import (
    CalibrationRun,
    Competition,
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    Player,
    PlayerMatchStat,
    PlayerRating,
    PlayerValue,
    SourceSyncRun,
    StandingSnapshot,
    Team,
    TeamMatchStat,
    TeamMembership,
    TeamRating,
)
from app.predictions.service import run_prediction_snapshots


RAW_WORLDCUP_2026 = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "raw"
    / "stage7"
    / "worldcup"
    / "worldcup_2026.json"
)
RAW_STAGE7_ROOT = RAW_WORLDCUP_2026.parents[1]


def test_worldcup_payload_contains_real_104_match_schedule() -> None:
    payload = build_worldcup_2026_payload(RAW_WORLDCUP_2026)

    assert payload.category_counts["competitions"] == 1
    assert payload.category_counts["seasons"] == 1
    assert payload.category_counts["matches"] == 104
    assert payload.category_counts["teams"] >= 48

    opener = next(match for match in payload.matches if match["source_match_id"].endswith("mexico_south_africa"))
    assert opener["kickoff_at"] == "2026-06-11T19:00:00+00:00"
    assert opener["home_team_source_id"] == "Mexico"
    assert opener["away_team_source_id"] == "South Africa"
    assert opener["stage"] == "Group A"
    assert opener["round"] == "Matchday 1"
    assert opener["status"] == "scheduled"
    assert opener["target_wdl"] is None
    assert opener["venue_city"] == "Mexico City"
    assert opener["venue_country_code"] == "MEX"
    assert opener["venue_type"] == "host_country_neutral"


def test_worldcup_payload_country_codes_cover_actual_group_teams() -> None:
    payload = build_worldcup_2026_payload(RAW_WORLDCUP_2026)
    country_codes = {
        team["canonical_name"]: team["country_code"]
        for team in payload.teams
        if team["canonical_name"] not in {"W101", "W102"}
    }

    assert country_codes["Bosnia and Herzegovina"] == "BIH"
    assert country_codes["Curaçao"] == "CUW"
    assert country_codes["DR Congo"] == "COD"
    assert country_codes["Netherlands"] == "NED"
    assert country_codes["New Zealand"] == "NZL"


def test_full_worldcup_payload_fits_postgres_match_column_widths() -> None:
    payload = build_worldcup_2026_payload(
        RAW_WORLDCUP_2026,
        include_training_data=True,
        training_raw_root=RAW_STAGE7_ROOT,
    )

    assert max(len(str(match["id"])) for match in payload.matches) <= 128
    assert max(len(str(match["source_match_id"])) for match in payload.matches) <= 128
    assert max(
        len(str(match["venue_city"]))
        for match in payload.matches
        if match.get("venue_city") is not None
    ) <= 128


def test_full_worldcup_payload_includes_training_feature_feedstock() -> None:
    payload = build_worldcup_2026_payload(
        RAW_WORLDCUP_2026,
        include_training_data=True,
        training_raw_root=RAW_STAGE7_ROOT,
    )

    completed_training_matches = [
        match for match in payload.matches if match["target_wdl"] in {"H", "D", "A"}
    ]

    assert completed_training_matches
    assert len(payload.team_match_stats) == len(completed_training_matches) * 2
    assert len(payload.standings_snapshots) >= len(completed_training_matches) * 2
    assert len(payload.team_ratings) >= len(completed_training_matches) * 2

    stat = payload.team_match_stats[0]
    assert stat["source"] == "stage7_score_proxy"
    assert stat["xg"] is not None
    assert stat["shots"] is not None
    assert stat["set_piece_xg"] is not None
    assert stat["metadata_json"]["proxy_only"] is True

    rating = payload.team_ratings[0]
    assert rating["rating_type"] == "stage7_pre_match_elo"
    assert (
        rating["metadata_json"]["leakage_guard"]
        == "rating captured before applying this match result"
    )


def test_worldcup_payload_uses_called_up_spain_squad_names_and_values() -> None:
    payload = build_worldcup_2026_payload(
        RAW_WORLDCUP_2026,
        include_training_data=True,
        training_raw_root=RAW_STAGE7_ROOT,
    )

    spain_player_source_ids = {
        membership["player_source_id"]
        for membership in payload.team_memberships
        if membership["team_source_id"] == "Spain"
    }
    spain_players_by_source_id = {
        str(player["source_id"]): player
        for player in payload.players
        if player["source_id"] in spain_player_source_ids
    }
    spain_names = {
        str(player["canonical_name"]) for player in spain_players_by_source_id.values()
    }
    values_by_source_id = {
        value["player_source_id"]: value
        for value in payload.player_values
        if value["team_source_id"] == "Spain"
    }

    assert len(spain_players_by_source_id) == 26
    assert "Spain Winger 21" not in spain_names
    assert {"Nico Williams", "Lamine Yamal", "Pedri", "Rodri"}.issubset(spain_names)

    nico = next(
        player
        for player in spain_players_by_source_id.values()
        if player["canonical_name"] == "Nico Williams"
    )
    nico_value = values_by_source_id[nico["source_id"]]
    assert nico["primary_position"] == "Winger"
    assert nico_value["market_value"] == 40_000_000
    assert nico_value["currency"] == "EUR"


def test_worldcup_payload_uses_called_up_squads_for_every_group_team() -> None:
    payload = build_worldcup_2026_payload(
        RAW_WORLDCUP_2026,
        include_training_data=True,
        training_raw_root=RAW_STAGE7_ROOT,
    )

    group_team_names = {
        str(match[f"{side}_team_source_id"])
        for match in payload.matches
        if str(match["source_match_id"]).startswith("worldcup_2026_2026_")
        and str(match["stage"]).startswith("Group ")
        for side in ("home", "away")
    }
    players_by_source_id = {str(player["source_id"]): player for player in payload.players}
    memberships_by_team: dict[str, set[str]] = {}
    for membership in payload.team_memberships:
        memberships_by_team.setdefault(str(membership["team_source_id"]), set()).add(
            str(membership["player_source_id"])
        )

    assert len(group_team_names) == 48
    assert set(memberships_by_team) >= group_team_names

    generated_name_pattern = re.compile(
        r" .+ (0[1-9]|1[0-9]|2[0-9])$",
    )
    missing_or_generated: dict[str, list[str]] = {}
    for team_name in sorted(group_team_names):
        team_player_ids = memberships_by_team[team_name]
        team_names = {
            str(players_by_source_id[player_source_id]["canonical_name"])
            for player_source_id in team_player_ids
        }
        generated_names = [
            name
            for name in team_names
            if name.startswith(f"{team_name} ") and generated_name_pattern.search(name)
        ]
        if len(team_names) != 26 or generated_names:
            missing_or_generated[team_name] = sorted(generated_names)

    assert missing_or_generated == {}

    all_names = {str(player["canonical_name"]) for player in payload.players}
    assert {"Kylian Mbappe", "Lionel Messi", "Cristiano Ronaldo", "Mohamed Salah"}.issubset(
        all_names
    )


def test_worldcup_payload_includes_confirmed_fifa_opener_lineups() -> None:
    payload = build_worldcup_2026_payload(
        RAW_WORLDCUP_2026,
        include_training_data=True,
        training_raw_root=RAW_STAGE7_ROOT,
        training_cutoff=datetime(2026, 6, 15, 12, tzinfo=timezone.utc),
    )

    opener_lineups = [
        lineup
        for lineup in payload.lineups
        if lineup["match_source_id"] == "worldcup_2026_2026_06_11_mexico_south_africa"
    ]
    assert len(opener_lineups) == 2
    assert {lineup["team_source_id"] for lineup in opener_lineups} == {
        "Mexico",
        "South Africa",
    }
    assert {lineup["formation"] for lineup in opener_lineups} == {"4-1-2-3", "5-3-2"}
    assert all(lineup["status"] == "confirmed" for lineup in opener_lineups)

    players_by_source_id = {player["source_id"]: player for player in payload.players}
    opener_starter_ids = {
        lineup_player["player_source_id"]
        for lineup_player in payload.lineup_players
        if lineup_player["lineup_id"] in {lineup["id"] for lineup in opener_lineups}
    }
    starter_names = {
        str(players_by_source_id[player_source_id]["canonical_name"])
        for player_source_id in opener_starter_ids
    }

    assert len(opener_starter_ids) == 22
    assert {"Julian Quinones", "Raul Jimenez", "Ronwen Williams", "Lyle Foster"}.issubset(
        starter_names
    )


def test_seed_worldcup_2026_persists_real_fixtures_and_sync_run(db_session: Session) -> None:
    run = seed_worldcup_2026(
        db_session,
        raw_path=RAW_WORLDCUP_2026,
        include_training_data=False,
    )

    assert run.source_key == "fixture_sync"
    assert run.source_type == "fixtures"
    assert run.status == "success"
    assert run.records_seen >= 104
    assert run.metadata_json["adapter"] == "WorldCup2026FixtureAdapter"
    assert run.metadata_json["categories"]["matches"] == 104

    competition = db_session.scalars(select(Competition)).one()
    assert competition.name == "FIFA World Cup"
    assert competition.slug == "fifa_world_cup"
    assert competition.team_type == "national"

    assert db_session.scalar(select(func.count()).select_from(Match)) == 104
    assert db_session.scalar(select(func.count()).select_from(Match).where(Match.status == "final")) == 0

    opener = db_session.scalars(
        select(Match)
        .where(Match.kickoff_at == datetime(2026, 6, 11, 19, tzinfo=timezone.utc))
        .order_by(Match.id.asc())
    ).one()
    assert opener.home_team.canonical_name == "Mexico"
    assert opener.away_team.canonical_name == "South Africa"
    assert opener.target_wdl is None
    assert opener.venue_city == "Mexico City"
    assert opener.venue_country_code == "MEX"
    assert opener.venue_type == "host_country_neutral"

    final = db_session.scalars(
        select(Match)
        .where(Match.round == "Final")
        .order_by(Match.kickoff_at.asc())
    ).one()
    assert final.kickoff_at.replace(tzinfo=timezone.utc) == datetime(
        2026,
        7,
        19,
        19,
        tzinfo=timezone.utc,
    )
    assert final.venue_city == "New York/New Jersey"
    assert final.venue_country_code == "USA"

    assert db_session.scalars(select(Team).where(Team.canonical_name == "Springfield FC")).first() is None
    assert db_session.scalar(select(func.count()).select_from(SourceSyncRun)) == 1


def test_seed_worldcup_2026_is_idempotent(db_session: Session) -> None:
    seed_worldcup_2026(
        db_session,
        raw_path=RAW_WORLDCUP_2026,
        include_training_data=False,
    )
    seed_worldcup_2026(
        db_session,
        raw_path=RAW_WORLDCUP_2026,
        include_training_data=False,
    )

    assert db_session.scalar(select(func.count()).select_from(Match)) == 104
    assert db_session.scalar(select(func.count()).select_from(Competition)) == 1


def test_worldcup_model_population_supports_lineups_chemistry_and_recalibration(
    db_session: Session,
) -> None:
    seed_worldcup_2026(
        db_session,
        raw_path=RAW_WORLDCUP_2026,
        training_raw_root=RAW_STAGE7_ROOT,
        include_training_data=True,
    )

    assert db_session.scalar(select(func.count()).select_from(Match)) > 600
    assert db_session.scalar(select(func.count()).select_from(Player)) >= 48 * 23
    assert db_session.scalar(select(func.count()).select_from(TeamMembership)) >= 48 * 23
    assert db_session.scalar(select(func.count()).select_from(PlayerValue)) >= 48 * 23
    assert db_session.scalar(select(func.count()).select_from(PlayerRating)) >= 48 * 23 * 3
    assert db_session.scalar(select(func.count()).select_from(PlayerMatchStat)) > 2_000
    assert db_session.scalar(select(func.count()).select_from(TeamMatchStat)) > 10_000
    assert db_session.scalar(select(func.count()).select_from(StandingSnapshot)) > 10_000
    assert db_session.scalar(select(func.count()).select_from(TeamRating)) > 10_000

    backfill = backfill_historical_scored_predictions(
        db_session,
        as_of=datetime(2026, 6, 7, 12, tzinfo=timezone.utc),
        limit=700,
    )
    recalibration = fit_rolling_calibrator(
        db_session,
        as_of=datetime(2026, 6, 7, 13, tzinfo=timezone.utc),
        min_samples=500,
        window_size=700,
    )
    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 7, 14, tzinfo=timezone.utc),
    )

    assert backfill.scored_predictions >= 700
    assert recalibration.is_trained is True
    assert recalibration.sample_count >= 500
    assert run.calibration_version == recalibration.calibration_version

    predictions = db_session.scalars(
        select(MatchPrediction).where(MatchPrediction.prediction_run_id == run.id)
    ).all()
    assert len(predictions) == 104
    assert all(prediction.is_calibrated for prediction in predictions)

    lineup_snapshots = db_session.scalars(select(LineupFeatureSnapshot)).all()
    match_feature_snapshots = db_session.scalars(select(MatchFeatureSnapshot)).all()
    assert len(lineup_snapshots) >= 104
    assert len(match_feature_snapshots) >= 104

    opener_prediction = next(
        prediction
        for prediction in predictions
        if prediction.match.home_team.canonical_name == "Mexico"
        and prediction.match.away_team.canonical_name == "South Africa"
    )
    assert opener_prediction.lineup_snapshot is not None
    assert opener_prediction.match_feature_snapshot is not None
    assert opener_prediction.lineup_snapshot.home_status == "expected"
    assert opener_prediction.lineup_snapshot.away_status == "expected"
    assert opener_prediction.lineup_snapshot.expected_xi_value_home > 0
    assert opener_prediction.lineup_snapshot.expected_xi_value_away > 0
    assert (
        opener_prediction.match_feature_snapshot.features_jsonb["chemistry"]["home"][
            "pair_links"
        ]
    )
    assert opener_prediction.match_feature_snapshot.lineup_chemistry_home > 0.5

    france_prediction = next(
        prediction
        for prediction in predictions
        if prediction.match.home_team.canonical_name == "France"
        and prediction.match.away_team.canonical_name == "Senegal"
    )
    assert france_prediction.lineup_snapshot is not None
    france_starter_names = {
        starter["player_name"]
        for starter in france_prediction.lineup_snapshot.features_json["home"]["starters"]
    }
    senegal_starter_names = {
        starter["player_name"]
        for starter in france_prediction.lineup_snapshot.features_json["away"]["starters"]
    }
    assert not any(name.startswith("France ") for name in france_starter_names)
    assert not any(name.startswith("Senegal ") for name in senegal_starter_names)

    calibration_run = db_session.get(CalibrationRun, recalibration.calibration_run_id)
    assert calibration_run is not None
    assert calibration_run.parameters_json["biases"] != [0.0, 0.0, 0.0]
