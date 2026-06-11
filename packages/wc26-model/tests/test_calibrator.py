from __future__ import annotations

import pytest

from wc26.evaluation.metrics import CalibrationRecord, ProbabilityTriplet
from wc26.models.calibrator import RollingCalibrator


def test_calibrator_returns_identity_with_insufficient_history_warning() -> None:
    calibrator = RollingCalibrator(min_samples=3, window_size=10)
    result = calibrator.fit([
        CalibrationRecord(ProbabilityTriplet(0.50, 0.30, 0.20), "H"),
        CalibrationRecord(ProbabilityTriplet(0.35, 0.35, 0.30), "D"),
    ])

    calibrated = calibrator.calibrate(ProbabilityTriplet(0.45, 0.28, 0.27))

    assert result.is_trained is False
    assert result.warning == "insufficient_prior_history"
    assert calibrated == ProbabilityTriplet(0.45, 0.28, 0.27)


def test_calibrator_preserves_valid_probability_triplet_shape() -> None:
    calibrator = RollingCalibrator(min_samples=3, window_size=10)
    calibrator.fit([
        CalibrationRecord(ProbabilityTriplet(0.60, 0.25, 0.15), "H"),
        CalibrationRecord(ProbabilityTriplet(0.58, 0.26, 0.16), "H"),
        CalibrationRecord(ProbabilityTriplet(0.20, 0.22, 0.58), "A"),
        CalibrationRecord(ProbabilityTriplet(0.24, 0.42, 0.34), "D"),
    ])

    calibrated = calibrator.calibrate(ProbabilityTriplet(0.52, 0.28, 0.20))

    assert calibrated.p_home >= 0
    assert calibrated.p_draw >= 0
    assert calibrated.p_away >= 0
    assert calibrated.p_home + calibrated.p_draw + calibrated.p_away == pytest.approx(1.0)


def test_calibrator_uses_only_rolling_window_records() -> None:
    calibrator = RollingCalibrator(min_samples=3, window_size=3)
    result = calibrator.fit([
        CalibrationRecord(ProbabilityTriplet(0.90, 0.05, 0.05), "H"),
        CalibrationRecord(ProbabilityTriplet(0.80, 0.10, 0.10), "H"),
        CalibrationRecord(ProbabilityTriplet(0.20, 0.20, 0.60), "A"),
        CalibrationRecord(ProbabilityTriplet(0.22, 0.18, 0.60), "A"),
        CalibrationRecord(ProbabilityTriplet(0.25, 0.15, 0.60), "A"),
    ])

    calibrated = calibrator.calibrate(ProbabilityTriplet(0.50, 0.20, 0.30))

    assert result.sample_count == 3
    assert calibrated.p_away > 0.30
    assert calibrated.p_home < 0.50
