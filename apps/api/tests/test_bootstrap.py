from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.bootstrap import bootstrap_model_data


def test_bootstrap_model_data_populates_visible_worldcup_values_and_chemistry(
    db_session: Session,
) -> None:
    summary = bootstrap_model_data(
        db_session,
        as_of=datetime(2026, 6, 7, 12, tzinfo=timezone.utc),
        min_samples=500,
    )

    assert summary.worldcup_matches == 104
    assert summary.lineup_snapshots == 104
    assert summary.match_feature_snapshots == 104
    assert summary.matches_with_lineup_valuation == 104
    assert summary.matches_with_chemistry_values == 104
    assert summary.calibration_sample_count >= 500
