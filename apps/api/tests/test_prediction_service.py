from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ingestion.seed_demo import seed_demo_data
from app.models import (
    LineupFeatureSnapshot,
    Match,
    MatchFeatureSnapshot,
    MatchPrediction,
    PredictionComponent,
    PredictionRun,
)
from app.predictions.service import run_prediction_snapshots


def assert_valid_probability_triplet(prediction: MatchPrediction) -> None:
    assert prediction.p_home >= 0
    assert prediction.p_draw >= 0
    assert prediction.p_away >= 0
    assert prediction.p_home + prediction.p_draw + prediction.p_away == pytest.approx(1.0)


def test_prediction_service_persists_runs_snapshots_and_components(db_session: Session) -> None:
    seed_demo_data(db_session)

    run = run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )

    scheduled_count = db_session.scalar(
        select(func.count()).select_from(Match).where(Match.status == "scheduled")
    )
    predictions = db_session.scalars(select(MatchPrediction)).all()
    components = db_session.scalars(select(PredictionComponent)).all()
    lineup_snapshots = db_session.scalars(select(LineupFeatureSnapshot)).all()
    match_feature_snapshots = db_session.scalars(select(MatchFeatureSnapshot)).all()

    assert run.status == "completed"
    assert run.model_version == "wdl_snapshot_v0"
    assert db_session.scalar(select(func.count()).select_from(PredictionRun)) == 1
    assert len(predictions) == scheduled_count
    assert len(components) == scheduled_count * 5
    assert len(lineup_snapshots) == scheduled_count
    assert len(match_feature_snapshots) == scheduled_count
    for prediction in predictions:
        assert prediction.prediction_run_id == run.id
        assert prediction.feature_version == "stage5_chemistry_matchup_v0"
        assert prediction.calibration_version == "uncalibrated_v0"
        assert prediction.is_calibrated is False
        assert prediction.status == "current"
        assert prediction.predicted_class in {"H", "D", "A"}
        assert prediction.confidence in {"low", "medium", "high"}
        assert_valid_probability_triplet(prediction)
        component_names = {component.component_name for component in prediction.components}
        assert component_names == {"elo", "poisson_score_model", "blend", "chemistry", "matchup"}
        chemistry_component = next(
            component for component in prediction.components if component.component_name == "chemistry"
        )
        matchup_component = next(
            component for component in prediction.components if component.component_name == "matchup"
        )
        assert chemistry_component.weight == 0.0
        assert matchup_component.weight == 0.0
        assert chemistry_component.details_json["included_in_blender"] is False
        assert matchup_component.details_json["included_in_blender"] is False
        assert chemistry_component.details_json["feature_version"] == "chemistry_v0"
        assert matchup_component.details_json["feature_version"] == "matchup_v0"
        assert prediction.lineup_snapshot is not None
        assert prediction.match_feature_snapshot is not None
        assert prediction.match_feature_snapshot.match_id == prediction.match_id
        assert prediction.match_feature_snapshot.feature_version == "stage5_chemistry_matchup_v0"
        assert prediction.match_feature_snapshot.chemistry_feature_version == "chemistry_v0"
        assert prediction.match_feature_snapshot.matchup_feature_version == "matchup_v0"
        assert prediction.match_feature_snapshot.features_jsonb["chemistry"]["feature_version"] == "chemistry_v0"
        assert prediction.match_feature_snapshot.features_jsonb["matchups"]["feature_version"] == "matchup_v0"
        assert prediction.match_feature_snapshot.lineup_chemistry_diff == pytest.approx(
            prediction.match_feature_snapshot.features_jsonb["chemistry"]["features"][
                "lineup_chemistry_diff"
            ]
        )
        assert prediction.lineup_snapshot.match_id == prediction.match_id
        assert set(prediction.lineup_snapshot.features_json["features"]) >= {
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


def test_prediction_service_creates_new_snapshot_without_mutating_locked_prediction(
    db_session: Session,
) -> None:
    seed_demo_data(db_session)

    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 10, 12, tzinfo=timezone.utc),
    )
    first_prediction = db_session.scalars(
        select(MatchPrediction).order_by(MatchPrediction.predicted_at.asc())
    ).first()
    assert first_prediction is not None
    first_prediction.status = "locked"
    first_values = (
        first_prediction.id,
        first_prediction.match_id,
        first_prediction.p_home,
        first_prediction.p_draw,
        first_prediction.p_away,
        first_prediction.predicted_at,
    )
    db_session.commit()

    run_prediction_snapshots(
        db_session,
        predicted_at=datetime(2026, 6, 11, 12, tzinfo=timezone.utc),
    )

    unchanged = db_session.get(MatchPrediction, first_values[0])
    assert unchanged is not None
    assert (
        unchanged.id,
        unchanged.match_id,
        unchanged.p_home,
        unchanged.p_draw,
        unchanged.p_away,
        unchanged.predicted_at,
    ) == first_values
    assert unchanged.status == "locked"

    snapshots_for_match = db_session.scalars(
        select(MatchPrediction).where(MatchPrediction.match_id == first_values[1])
    ).all()
    assert len(snapshots_for_match) == 2
