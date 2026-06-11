from __future__ import annotations

from dataclasses import dataclass
from math import exp, log
from typing import Iterable

from wc26.evaluation.metrics import (
    CLASSES,
    CalibrationRecord,
    ProbabilityTriplet,
    normalize_probability_triplet,
)


@dataclass(frozen=True)
class CalibratorFitResult:
    is_trained: bool
    sample_count: int
    warning: str | None = None


class RollingCalibrator:
    def __init__(
        self,
        *,
        min_samples: int = 500,
        window_size: int = 3000,
        epsilon: float = 1e-6,
    ) -> None:
        if min_samples < 1:
            raise ValueError("min_samples must be positive")
        if window_size < 1:
            raise ValueError("window_size must be positive")
        self.min_samples = min_samples
        self.window_size = window_size
        self.epsilon = epsilon
        self._biases = [0.0, 0.0, 0.0]
        self._is_trained = False
        self._sample_count = 0

    @property
    def is_trained(self) -> bool:
        return self._is_trained

    @property
    def sample_count(self) -> int:
        return self._sample_count

    @property
    def biases(self) -> tuple[float, float, float]:
        return (self._biases[0], self._biases[1], self._biases[2])

    def fit(self, records: Iterable[CalibrationRecord]) -> CalibratorFitResult:
        window = list(records)[-self.window_size :]
        self._sample_count = len(window)
        if len(window) < self.min_samples:
            self._biases = [0.0, 0.0, 0.0]
            self._is_trained = False
            return CalibratorFitResult(
                is_trained=False,
                sample_count=len(window),
                warning="insufficient_prior_history",
            )

        avg_predicted = [
            sum(record.probabilities.as_tuple()[index] for record in window) / len(window)
            for index in range(len(CLASSES))
        ]
        observed = [
            sum(1 for record in window if record.target == class_name) / len(window)
            for class_name in CLASSES
        ]
        self._biases = [
            log(max(self.epsilon, observed_value))
            - log(max(self.epsilon, predicted_value))
            for observed_value, predicted_value in zip(observed, avg_predicted)
        ]
        self._is_trained = True
        return CalibratorFitResult(is_trained=True, sample_count=len(window))

    def calibrate(self, probabilities: ProbabilityTriplet) -> ProbabilityTriplet:
        if not self._is_trained:
            return probabilities
        logits = [
            log(max(self.epsilon, probability)) + bias
            for probability, bias in zip(probabilities.as_tuple(), self._biases)
        ]
        max_logit = max(logits)
        exps = [exp(logit - max_logit) for logit in logits]
        return normalize_probability_triplet(exps[0], exps[1], exps[2])
