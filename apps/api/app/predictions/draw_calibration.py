from __future__ import annotations

from dataclasses import dataclass
from math import exp, isfinite, log
from typing import Iterable

from app.predictions.probabilities import WdlProbabilities, normalize_probability_triplet

MIN_PROBABILITY = 1e-12


@dataclass(frozen=True)
class DrawCalibrationSample:
    probabilities: WdlProbabilities
    result_wdl: str
    weight: float = 1.0


@dataclass(frozen=True)
class DrawCalibrationDiagnostics:
    sample_count: int = 0
    observed_draw_rate: float = 0.0
    predicted_draw_rate: float = 0.0
    calibration_gap: float = 0.0
    draw_log_loss: float = 0.0
    baseline_draw_log_loss: float | None = None
    selected_logit_lift: float | None = None
    selected_rho: float | None = None

    def as_dict(self) -> dict[str, float | int | None]:
        return {
            "sample_count": self.sample_count,
            "observed_draw_rate": self.observed_draw_rate,
            "predicted_draw_rate": self.predicted_draw_rate,
            "calibration_gap": self.calibration_gap,
            "draw_log_loss": self.draw_log_loss,
            "baseline_draw_log_loss": self.baseline_draw_log_loss,
            "selected_logit_lift": self.selected_logit_lift,
            "selected_rho": self.selected_rho,
        }


@dataclass(frozen=True)
class DrawLogitLiftSelection:
    logit_lift: float
    draw_log_loss: float
    baseline_draw_log_loss: float
    diagnostics: DrawCalibrationDiagnostics


def build_draw_calibration_diagnostics(
    samples: Iterable[DrawCalibrationSample],
    *,
    baseline_draw_log_loss: float | None = None,
    selected_logit_lift: float | None = None,
    selected_rho: float | None = None,
) -> DrawCalibrationDiagnostics:
    sample_list = [sample for sample in samples if _valid_weight(sample.weight)]
    if not sample_list:
        return DrawCalibrationDiagnostics(
            baseline_draw_log_loss=baseline_draw_log_loss,
            selected_logit_lift=selected_logit_lift,
            selected_rho=selected_rho,
        )

    observed_draws = sum(1 for sample in sample_list if sample.result_wdl == "D")
    predicted_draws = sum(sample.probabilities.p_draw for sample in sample_list)
    observed_draw_rate = observed_draws / len(sample_list)
    predicted_draw_rate = predicted_draws / len(sample_list)
    return DrawCalibrationDiagnostics(
        sample_count=len(sample_list),
        observed_draw_rate=observed_draw_rate,
        predicted_draw_rate=predicted_draw_rate,
        calibration_gap=predicted_draw_rate - observed_draw_rate,
        draw_log_loss=draw_log_loss(sample_list),
        baseline_draw_log_loss=baseline_draw_log_loss,
        selected_logit_lift=selected_logit_lift,
        selected_rho=selected_rho,
    )


def draw_log_loss(samples: Iterable[DrawCalibrationSample]) -> float:
    total_weight = 0.0
    total_loss = 0.0
    for sample in samples:
        if not _valid_weight(sample.weight):
            continue
        draw_probability = _clamp_probability(sample.probabilities.p_draw)
        event_probability = (
            draw_probability if sample.result_wdl == "D" else 1.0 - draw_probability
        )
        total_weight += sample.weight
        total_loss -= sample.weight * log(_clamp_probability(event_probability))
    if total_weight <= 0:
        return 0.0
    return total_loss / total_weight


def select_bounded_draw_logit_lift(
    samples: Iterable[DrawCalibrationSample],
    *,
    max_abs_logit_lift: float,
    step: float = 0.01,
) -> DrawLogitLiftSelection:
    sample_list = list(samples)
    max_abs_logit_lift = max(0.0, max_abs_logit_lift)
    baseline_loss = draw_log_loss(sample_list)
    candidates = _logit_lift_candidates(max_abs_logit_lift, step=step)
    scored = [
        (
            draw_log_loss(_samples_with_draw_lift(sample_list, logit_lift)),
            abs(logit_lift),
            logit_lift,
        )
        for logit_lift in candidates
    ]
    best_loss, _abs_lift, best_lift = min(scored, key=lambda item: (item[0], item[1]))
    if best_loss > baseline_loss:
        best_lift = 0.0
        best_loss = baseline_loss
    diagnostics = build_draw_calibration_diagnostics(
        _samples_with_draw_lift(sample_list, best_lift),
        baseline_draw_log_loss=baseline_loss,
        selected_logit_lift=best_lift,
    )
    return DrawLogitLiftSelection(
        logit_lift=best_lift,
        draw_log_loss=best_loss,
        baseline_draw_log_loss=baseline_loss,
        diagnostics=diagnostics,
    )


def apply_draw_logit_lift(
    probabilities: WdlProbabilities,
    *,
    logit_lift: float,
) -> WdlProbabilities:
    return normalize_probability_triplet(
        probabilities.p_home,
        probabilities.p_draw * exp(logit_lift),
        probabilities.p_away,
    )


def _samples_with_draw_lift(
    samples: Iterable[DrawCalibrationSample],
    logit_lift: float,
) -> list[DrawCalibrationSample]:
    return [
        DrawCalibrationSample(
            probabilities=apply_draw_logit_lift(
                sample.probabilities,
                logit_lift=logit_lift,
            ),
            result_wdl=sample.result_wdl,
            weight=sample.weight,
        )
        for sample in samples
    ]


def _logit_lift_candidates(max_abs_logit_lift: float, *, step: float) -> list[float]:
    if max_abs_logit_lift <= 0:
        return [0.0]
    step = max(0.001, step)
    count = int(max_abs_logit_lift / step)
    candidates = {
        round(index * step, 6)
        for index in range(-count, count + 1)
        if abs(index * step) <= max_abs_logit_lift
    }
    candidates.update({-max_abs_logit_lift, 0.0, max_abs_logit_lift})
    return sorted(candidates)


def _clamp_probability(value: float) -> float:
    return min(1.0 - MIN_PROBABILITY, max(MIN_PROBABILITY, value))


def _valid_weight(value: float) -> bool:
    return isfinite(value) and value > 0.0
