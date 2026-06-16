from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.features.training_dataset import TrainingFeatureRow
from app.ingestion.worldcup import seed_worldcup_2026
from app.jobs.feature_blender import (
    BlenderSample,
    evaluate_and_promote_feature_blender,
    select_feature_groups_walk_forward,
)
from app.models import CalibrationRun, ModelMetric
from app.predictions.probabilities import WdlProbabilities


RAW_WORLDCUP_2026 = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "raw"
    / "stage7"
    / "worldcup"
    / "worldcup_2026.json"
)
RAW_STAGE7_ROOT = RAW_WORLDCUP_2026.parents[1]


def test_walk_forward_promotes_only_feature_groups_that_beat_fixed_blend() -> None:
    samples = [
        BlenderSample(
            match_id=f"match_{index}",
            kickoff_at=datetime(2025, 1, 1, tzinfo=timezone.utc)
            + timedelta(days=index),
            target_wdl="H" if index % 2 == 0 else "A",
            baseline_probabilities=WdlProbabilities(0.34, 0.32, 0.34),
            features={
                "result_signal": 1.0 if index % 2 == 0 else -1.0,
                "noise": float((index * 7) % 5),
            },
            feature_version="unit_test_features",
        )
        for index in range(80)
    ]

    result = select_feature_groups_walk_forward(
        samples,
        feature_groups={
            "signal": ("result_signal",),
            "noise": ("noise",),
        },
        min_train_samples=30,
        min_eval_samples=20,
        fold_size=10,
        min_log_loss_improvement=0.02,
    )

    baseline = result.metrics_by_model["fixed_blend"]
    promoted = result.metrics_by_model["learned_blender:signal"]

    assert result.promoted_feature_groups == ("signal",)
    assert "noise" not in result.promoted_feature_groups
    assert promoted.log_loss < baseline.log_loss - 0.02
    assert result.metrics_by_model["learned_calibrator"].sample_count == baseline.sample_count
    assert result.final_model.feature_names == ("result_signal",)


def test_feature_blender_evaluation_persists_walk_forward_promotion_artifact(
    db_session: Session,
) -> None:
    seed_worldcup_2026(
        db_session,
        raw_path=RAW_WORLDCUP_2026,
        training_raw_root=RAW_STAGE7_ROOT,
        include_training_data=True,
    )

    result = evaluate_and_promote_feature_blender(
        db_session,
        as_of=datetime(2026, 6, 7, 12, tzinfo=timezone.utc),
        limit=220,
        min_train_samples=80,
        min_eval_samples=40,
        fold_size=40,
        min_log_loss_improvement=0.0,
    )

    calibration_run = db_session.get(CalibrationRun, result.calibration_run_id)
    assert calibration_run is not None
    assert result.sample_count == 220
    assert result.evaluation_sample_count >= 40
    assert calibration_run.calibration_version.startswith("blend_eval_")
    assert calibration_run.parameters_json["artifact_type"] == "feature_blender_evaluation"
    assert calibration_run.parameters_json["baseline_model"] == "fixed_blend_45_55"
    assert calibration_run.parameters_json["feature_version"] == "training_dataset_v0"
    assert "biases" not in calibration_run.parameters_json
    assert "fixed_blend" in calibration_run.parameters_json["candidate_metrics"]
    assert "validation_lifts" in calibration_run.parameters_json
    assert calibration_run.parameters_json["validation_lifts"]["fixed_blend"]["log_loss_lift"] == 0.0
    assert isinstance(
        calibration_run.parameters_json["promoted_feature_groups"],
        list,
    )

    metric_keys = {
        metric.model_key
        for metric in db_session.scalars(
            select(ModelMetric).where(
                ModelMetric.dimensions_json["source"].as_string()
                == "feature_blender_walk_forward"
            )
        )
    }
    assert "fixed_blend" in metric_keys
    assert "learned_calibrator" in metric_keys


def test_training_rows_convert_to_blender_samples_without_target_leakage() -> None:
    row = TrainingFeatureRow(
        match_id="match_1",
        kickoff_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        prediction_time_utc=datetime(2025, 1, 1, tzinfo=timezone.utc),
        target_wdl="H",
        feature_version="training_dataset_v0",
        features={
            "elo_rating_diff": 100.0,
            "standings_points_per_match_diff": 0.5,
            "target_wdl": "A",
        },
        sources={"leakage_guard": "features use rows strictly before prediction_time_utc"},
    )

    sample = BlenderSample.from_training_row(
        row,
        baseline_probabilities=WdlProbabilities(0.4, 0.3, 0.3),
    )

    assert sample.target_wdl == "H"
    assert sample.features["elo_rating_diff"] == pytest.approx(100.0)
    assert "target_wdl" not in sample.features
