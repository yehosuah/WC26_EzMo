from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, log
from typing import Iterable, Literal, Optional

OutcomeClass = Literal["H", "D", "A"]
CLASSES: tuple[OutcomeClass, OutcomeClass, OutcomeClass] = ("H", "D", "A")
PROBABILITY_TOLERANCE = 1e-6
EPSILON = 1e-15


@dataclass(frozen=True)
class ProbabilityTriplet:
    p_home: float
    p_draw: float
    p_away: float

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.p_home, self.p_draw, self.p_away)

    def probability_for(self, target: OutcomeClass) -> float:
        return {
            "H": self.p_home,
            "D": self.p_draw,
            "A": self.p_away,
        }[target]

    def predicted_class(self) -> OutcomeClass:
        values = {
            "H": self.p_home,
            "D": self.p_draw,
            "A": self.p_away,
        }
        return max(values, key=values.get)  # type: ignore[return-value]

    def confidence(self) -> float:
        return max(self.as_tuple())


@dataclass(frozen=True)
class CalibrationRecord:
    probabilities: ProbabilityTriplet
    target: OutcomeClass


@dataclass(frozen=True)
class CalibrationBucket:
    outcome_class: OutcomeClass
    bucket_index: int
    label: str
    lower_bound: float
    upper_bound: float
    count: int
    avg_predicted: Optional[float]
    observed_rate: Optional[float]
    calibration_error: Optional[float]


@dataclass(frozen=True)
class ConfidenceBucket:
    label: str
    lower_bound: float
    upper_bound: float
    count: int
    accuracy: Optional[float]
    avg_confidence: Optional[float]
    avg_log_loss: Optional[float]
    avg_brier_score: Optional[float]


def validate_probability_triplet(
    p_home: float,
    p_draw: float,
    p_away: float,
    *,
    tolerance: float = PROBABILITY_TOLERANCE,
) -> ProbabilityTriplet:
    values = (p_home, p_draw, p_away)
    if any(not isfinite(value) for value in values):
        raise ValueError("Probabilities must be finite")
    if any(value < 0 for value in values):
        raise ValueError("Probabilities must be non-negative")
    if abs(sum(values) - 1.0) > tolerance:
        raise ValueError("Probabilities must sum to 1.0")
    return ProbabilityTriplet(p_home=p_home, p_draw=p_draw, p_away=p_away)


def normalize_probability_triplet(
    p_home: float,
    p_draw: float,
    p_away: float,
) -> ProbabilityTriplet:
    values = (p_home, p_draw, p_away)
    if any(not isfinite(value) for value in values):
        raise ValueError("Probabilities must be finite")
    if any(value < 0 for value in values):
        raise ValueError("Probabilities must be non-negative")
    total = sum(values)
    if total <= 0:
        raise ValueError("Probability total must be positive")
    normalized_home = p_home / total
    normalized_draw = p_draw / total
    normalized_away = 1.0 - normalized_home - normalized_draw
    return validate_probability_triplet(normalized_home, normalized_draw, normalized_away)


def log_loss(probabilities: ProbabilityTriplet, target: str) -> float:
    valid_target = _validate_target(target)
    probability = max(EPSILON, probabilities.probability_for(valid_target))
    return -log(probability)


def multiclass_brier_score(probabilities: ProbabilityTriplet, target: str) -> float:
    valid_target = _validate_target(target)
    return sum(
        (probability - (1.0 if class_name == valid_target else 0.0)) ** 2
        for class_name, probability in zip(CLASSES, probabilities.as_tuple())
    )


def ranked_probability_score(probabilities: ProbabilityTriplet, target: str) -> float:
    valid_target = _validate_target(target)
    observed = [1.0 if class_name == valid_target else 0.0 for class_name in CLASSES]
    predicted = list(probabilities.as_tuple())
    score = 0.0
    for index in range(len(CLASSES) - 1):
        score += (sum(predicted[: index + 1]) - sum(observed[: index + 1])) ** 2
    return score / (len(CLASSES) - 1)


def classwise_calibration_buckets(
    records: Iterable[CalibrationRecord],
    *,
    bucket_count: int = 10,
) -> list[CalibrationBucket]:
    materialized = list(records)
    if bucket_count < 1:
        raise ValueError("bucket_count must be positive")

    buckets: list[CalibrationBucket] = []
    for class_index, outcome_class in enumerate(CLASSES):
        for bucket_index in range(bucket_count):
            lower = bucket_index / bucket_count
            upper = (bucket_index + 1) / bucket_count
            members = [
                record
                for record in materialized
                if _bucket_index(
                    record.probabilities.as_tuple()[class_index],
                    bucket_count=bucket_count,
                )
                == bucket_index
            ]
            if members:
                predicted_values = [
                    record.probabilities.as_tuple()[class_index] for record in members
                ]
                avg_predicted = sum(predicted_values) / len(predicted_values)
                observed_rate = (
                    sum(1 for record in members if record.target == outcome_class) / len(members)
                )
                error = abs(avg_predicted - observed_rate)
            else:
                avg_predicted = None
                observed_rate = None
                error = None
            buckets.append(
                CalibrationBucket(
                    outcome_class=outcome_class,
                    bucket_index=bucket_index,
                    label=f"{lower:.0%}-{upper:.0%}",
                    lower_bound=lower,
                    upper_bound=upper,
                    count=len(members),
                    avg_predicted=avg_predicted,
                    observed_rate=observed_rate,
                    calibration_error=error,
                )
            )
    return buckets


def expected_calibration_error_by_class(
    records: Iterable[CalibrationRecord],
    *,
    outcome_class: OutcomeClass,
    bucket_count: int = 10,
) -> float:
    materialized = list(records)
    if not materialized:
        return 0.0
    buckets = [
        bucket
        for bucket in classwise_calibration_buckets(materialized, bucket_count=bucket_count)
        if bucket.outcome_class == outcome_class and bucket.count > 0
    ]
    return sum(
        (bucket.count / len(materialized)) * (bucket.calibration_error or 0.0)
        for bucket in buckets
    )


def draw_calibration_error(
    records: Iterable[CalibrationRecord],
    *,
    bucket_count: int = 10,
) -> float:
    return expected_calibration_error_by_class(
        records,
        outcome_class="D",
        bucket_count=bucket_count,
    )


def confidence_bucket_summary(records: Iterable[CalibrationRecord]) -> list[ConfidenceBucket]:
    materialized = list(records)
    specs = [
        ("low", 0.0, 0.45),
        ("medium", 0.45, 0.60),
        ("high", 0.60, 1.0),
    ]
    buckets: list[ConfidenceBucket] = []
    for label, lower, upper in specs:
        members = [
            record
            for record in materialized
            if _in_confidence_bucket(record.probabilities.confidence(), lower, upper)
        ]
        if members:
            accuracy = (
                sum(
                    1
                    for record in members
                    if record.probabilities.predicted_class() == record.target
                )
                / len(members)
            )
            avg_confidence = sum(record.probabilities.confidence() for record in members) / len(
                members
            )
            avg_log_loss = sum(log_loss(record.probabilities, record.target) for record in members) / len(
                members
            )
            avg_brier_score = sum(
                multiclass_brier_score(record.probabilities, record.target)
                for record in members
            ) / len(members)
        else:
            accuracy = None
            avg_confidence = None
            avg_log_loss = None
            avg_brier_score = None
        buckets.append(
            ConfidenceBucket(
                label=label,
                lower_bound=lower,
                upper_bound=upper,
                count=len(members),
                accuracy=accuracy,
                avg_confidence=avg_confidence,
                avg_log_loss=avg_log_loss,
                avg_brier_score=avg_brier_score,
            )
        )
    return buckets


def _bucket_index(value: float, *, bucket_count: int) -> int:
    if value >= 1.0:
        return bucket_count - 1
    return max(0, min(bucket_count - 1, int(value * bucket_count)))


def _in_confidence_bucket(value: float, lower: float, upper: float) -> bool:
    if upper >= 1.0:
        return lower <= value <= upper
    return lower <= value < upper


def _validate_target(target: str) -> OutcomeClass:
    if target not in CLASSES:
        raise ValueError("target must be one of H, D, A")
    return target  # type: ignore[return-value]
