from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.features.training_dataset import build_training_feature_rows
from app.ingestion.worldcup import seed_worldcup_2026


RAW_WORLDCUP_2026 = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "raw"
    / "stage7"
    / "worldcup"
    / "worldcup_2026.json"
)
RAW_STAGE7_ROOT = RAW_WORLDCUP_2026.parents[1]


def test_training_feature_rows_use_prior_datalake_inputs(db_session: Session) -> None:
    seed_worldcup_2026(
        db_session,
        raw_path=RAW_WORLDCUP_2026,
        training_raw_root=RAW_STAGE7_ROOT,
        include_training_data=True,
    )

    rows = build_training_feature_rows(
        db_session,
        as_of=datetime(2026, 6, 7, 12, tzinfo=timezone.utc),
        limit=200,
    )

    assert rows
    assert all(row.target_wdl in {"H", "D", "A"} for row in rows)
    assert all("target_wdl" not in row.features for row in rows)
    assert all(row.prediction_time_utc <= row.kickoff_at for row in rows)

    row = next(
        candidate
        for candidate in rows
        if candidate.features["home_recent_match_count"] > 0
        and candidate.features["away_recent_match_count"] > 0
        and candidate.features["standings_points_per_match_diff"] is not None
    )
    assert row.feature_version == "training_dataset_v0"
    assert row.features["elo_rating_diff"] is not None
    assert row.features["team_rating_prior_diff"] == row.features["elo_rating_diff"]
    assert row.features["team_rating_uncertainty_diff"] is not None
    assert row.features["home_recent_xg_for"] is not None
    assert row.features["away_recent_xg_against"] is not None
    assert row.features["recent_xg_diff"] is not None
    assert row.features["recent_set_piece_xg_diff"] is not None
    assert row.features["recent_pressing_proxy_diff"] is not None
    assert row.features["rest_days_diff"] is not None
    assert "venue_altitude_m" in row.features
    assert "travel_distance_km_diff" in row.features
    assert "home_must_win_pressure" in row.features
    assert "away_rotation_risk" in row.features
    assert "xi_value_diff" in row.features
    assert "lineup_certainty_diff" in row.features
    assert "lineup_chemistry_diff" in row.features
    assert "central_spine_continuity_diff" in row.features
    assert "chemistry_matchup_diff" in row.features
    assert "style_matchup_diff" in row.features
    assert row.sources["lineup_features"] in {"stage4_lineup_snapshot", "unavailable"}
    assert row.sources["chemistry_matchup"] in {"stage5_chemistry_matchup_v0", "unavailable"}
    assert row.features["standings_points_per_match_diff"] is not None
    assert row.sources["team_match_stats"] == "stage7_score_proxy"
    assert row.sources["external_consensus"] in {"unavailable", "benchmark_only", "mixed"}
    assert row.sources["leakage_guard"] == "features use rows strictly before prediction_time_utc"

    record = row.to_record()
    assert record["target_wdl"] == row.target_wdl
    assert record["features"]["elo_rating_diff"] == row.features["elo_rating_diff"]
