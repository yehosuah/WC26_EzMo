from datetime import datetime, timezone
from pathlib import Path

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
    Team,
    TeamMembership,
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

    calibration_run = db_session.get(CalibrationRun, recalibration.calibration_run_id)
    assert calibration_run is not None
    assert calibration_run.parameters_json["biases"] != [0.0, 0.0, 0.0]
