from datetime import datetime, timedelta, timezone

import pytest

from app.models import Match
from app.predictions.draw_calibration import (
    DrawCalibrationSample,
    build_draw_calibration_diagnostics,
    draw_log_loss,
    select_bounded_draw_logit_lift,
)
from app.predictions.poisson import PoissonScoreModel
from app.predictions.probabilities import WdlProbabilities


def test_poisson_wdl_probabilities_sum_to_one() -> None:
    model = PoissonScoreModel(max_goals=10)

    probabilities = model.probabilities_from_lambdas(1.35, 1.1)

    assert probabilities.p_home + probabilities.p_draw + probabilities.p_away == pytest.approx(1.0)
    assert probabilities.p_home >= 0
    assert probabilities.p_draw >= 0
    assert probabilities.p_away >= 0


def test_poisson_equal_lambdas_are_symmetric_without_home_advantage() -> None:
    model = PoissonScoreModel(max_goals=10)

    probabilities = model.probabilities_from_lambdas(1.2, 1.2)

    assert probabilities.p_home == pytest.approx(probabilities.p_away)


def test_poisson_higher_home_lambda_increases_home_win_probability() -> None:
    model = PoissonScoreModel(max_goals=10)

    even = model.probabilities_from_lambdas(1.2, 1.2)
    home_favored = model.probabilities_from_lambdas(1.8, 0.9)

    assert home_favored.p_home > even.p_home


def test_draw_calibration_diagnostics_detect_under_and_over_predicted_draws() -> None:
    under_predicted = build_draw_calibration_diagnostics(
        [
            DrawCalibrationSample(WdlProbabilities(0.60, 0.10, 0.30), "D"),
            DrawCalibrationSample(WdlProbabilities(0.55, 0.15, 0.30), "H"),
            DrawCalibrationSample(WdlProbabilities(0.30, 0.20, 0.50), "D"),
        ]
    )
    over_predicted = build_draw_calibration_diagnostics(
        [
            DrawCalibrationSample(WdlProbabilities(0.30, 0.55, 0.15), "H"),
            DrawCalibrationSample(WdlProbabilities(0.25, 0.50, 0.25), "A"),
        ]
    )

    assert under_predicted.sample_count == 3
    assert under_predicted.observed_draw_rate == pytest.approx(2 / 3)
    assert under_predicted.predicted_draw_rate == pytest.approx(0.15)
    assert under_predicted.calibration_gap < 0
    assert over_predicted.calibration_gap > 0


def test_bounded_draw_logit_lift_never_worsens_draw_log_loss() -> None:
    samples = [
        DrawCalibrationSample(WdlProbabilities(0.45, 0.10, 0.45), "D"),
        DrawCalibrationSample(WdlProbabilities(0.50, 0.12, 0.38), "D"),
        DrawCalibrationSample(WdlProbabilities(0.60, 0.20, 0.20), "H"),
        DrawCalibrationSample(WdlProbabilities(0.25, 0.18, 0.57), "A"),
    ]
    baseline_loss = draw_log_loss(samples)

    selected = select_bounded_draw_logit_lift(samples, max_abs_logit_lift=0.30)

    assert abs(selected.logit_lift) <= 0.30
    assert selected.draw_log_loss <= baseline_loss
    assert selected.diagnostics.sample_count == 4


def test_poisson_fit_exposes_draw_calibration_and_keeps_rho_draw_safe() -> None:
    as_of = datetime(2026, 6, 1, tzinfo=timezone.utc)
    matches = [
        _match("draw_0", "alpha", "beta", as_of - timedelta(days=4), 0, 0),
        _match("draw_1", "beta", "alpha", as_of - timedelta(days=3), 1, 1),
        _match("home_0", "alpha", "gamma", as_of - timedelta(days=2), 2, 0),
        _match("away_0", "gamma", "beta", as_of - timedelta(days=1), 0, 2),
    ]
    model = PoissonScoreModel(max_goals=5, min_rho=-0.20, max_rho=0.20)

    model.fit(matches, as_of=as_of)
    _probabilities, metadata = model.predict(
        home_team_id="alpha",
        away_team_id="beta",
        is_neutral_site=True,
    )

    diagnostics = metadata["draw_calibration"]
    assert diagnostics["sample_count"] == 4
    assert diagnostics["observed_draw_rate"] == pytest.approx(0.5)
    assert "predicted_draw_rate" in diagnostics
    assert "calibration_gap" in diagnostics
    assert model.min_rho <= model.rho <= model.max_rho
    assert diagnostics["draw_log_loss"] <= diagnostics["baseline_draw_log_loss"]


def _match(
    match_id: str,
    home_team_id: str,
    away_team_id: str,
    kickoff_at: datetime,
    home_score: int,
    away_score: int,
) -> Match:
    return Match(
        id=match_id,
        source="test",
        source_match_id=match_id,
        competition_id="competition",
        season_id="season",
        home_team_id=home_team_id,
        away_team_id=away_team_id,
        kickoff_at=kickoff_at,
        status="final",
        home_score_ft=home_score,
        away_score_ft=away_score,
        target_wdl="H" if home_score > away_score else "D" if home_score == away_score else "A",
        is_neutral_site=True,
    )
