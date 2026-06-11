from __future__ import annotations

import math

import pytest

from wc26.evaluation.metrics import (
    CalibrationRecord,
    ProbabilityTriplet,
    classwise_calibration_buckets,
    confidence_bucket_summary,
    draw_calibration_error,
    log_loss,
    multiclass_brier_score,
    ranked_probability_score,
    validate_probability_triplet,
)


def test_validate_probability_triplet_accepts_only_valid_distribution() -> None:
    triplet = validate_probability_triplet(0.45, 0.25, 0.30)

    assert triplet == ProbabilityTriplet(p_home=0.45, p_draw=0.25, p_away=0.30)

    with pytest.raises(ValueError, match="finite"):
        validate_probability_triplet(math.nan, 0.25, 0.75)
    with pytest.raises(ValueError, match="non-negative"):
        validate_probability_triplet(0.7, -0.1, 0.4)
    with pytest.raises(ValueError, match="sum"):
        validate_probability_triplet(0.7, 0.2, 0.2)


def test_scoring_metrics_for_home_win() -> None:
    probabilities = ProbabilityTriplet(p_home=0.70, p_draw=0.20, p_away=0.10)

    assert log_loss(probabilities, "H") == pytest.approx(-math.log(0.70))
    assert multiclass_brier_score(probabilities, "H") == pytest.approx(
        (0.70 - 1.0) ** 2 + 0.20**2 + 0.10**2
    )
    assert ranked_probability_score(probabilities, "H") == pytest.approx(
        ((0.70 - 1.0) ** 2 + ((0.70 + 0.20) - 1.0) ** 2) / 2.0
    )


def test_scoring_metrics_reject_invalid_target() -> None:
    probabilities = ProbabilityTriplet(p_home=0.40, p_draw=0.35, p_away=0.25)

    with pytest.raises(ValueError, match="target"):
        log_loss(probabilities, "X")
    with pytest.raises(ValueError, match="target"):
        multiclass_brier_score(probabilities, "X")
    with pytest.raises(ValueError, match="target"):
        ranked_probability_score(probabilities, "X")


def test_classwise_calibration_buckets_separate_home_draw_and_away() -> None:
    records = [
        CalibrationRecord(ProbabilityTriplet(0.82, 0.10, 0.08), "H"),
        CalibrationRecord(ProbabilityTriplet(0.76, 0.14, 0.10), "A"),
        CalibrationRecord(ProbabilityTriplet(0.18, 0.55, 0.27), "D"),
        CalibrationRecord(ProbabilityTriplet(0.20, 0.52, 0.28), "H"),
        CalibrationRecord(ProbabilityTriplet(0.10, 0.12, 0.78), "A"),
    ]

    buckets = classwise_calibration_buckets(records, bucket_count=5)

    assert {bucket.outcome_class for bucket in buckets} == {"H", "D", "A"}
    draw_buckets = [bucket for bucket in buckets if bucket.outcome_class == "D"]
    assert any(bucket.count == 2 for bucket in draw_buckets)
    assert draw_calibration_error(records, bucket_count=5) > 0


def test_confidence_bucket_summary_groups_by_top_probability() -> None:
    records = [
        CalibrationRecord(ProbabilityTriplet(0.70, 0.20, 0.10), "H"),
        CalibrationRecord(ProbabilityTriplet(0.62, 0.25, 0.13), "A"),
        CalibrationRecord(ProbabilityTriplet(0.40, 0.35, 0.25), "D"),
    ]

    buckets = confidence_bucket_summary(records)

    assert [bucket.label for bucket in buckets] == ["low", "medium", "high"]
    high = next(bucket for bucket in buckets if bucket.label == "high")
    assert high.count == 2
    assert high.accuracy == pytest.approx(0.5)
