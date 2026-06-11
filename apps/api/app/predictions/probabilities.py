from __future__ import annotations

from dataclasses import dataclass
from math import isfinite, log

PROBABILITY_TOLERANCE = 1e-6


@dataclass(frozen=True)
class WdlProbabilities:
    p_home: float
    p_draw: float
    p_away: float

    def as_tuple(self) -> tuple[float, float, float]:
        return (self.p_home, self.p_draw, self.p_away)


def validate_probability_triplet(
    p_home: float,
    p_draw: float,
    p_away: float,
    *,
    tolerance: float = PROBABILITY_TOLERANCE,
) -> WdlProbabilities:
    values = (p_home, p_draw, p_away)
    if any(not isfinite(value) for value in values):
        raise ValueError("Probabilities must be finite")
    if any(value < 0 for value in values):
        raise ValueError("Probabilities must be non-negative")
    if abs(sum(values) - 1.0) > tolerance:
        raise ValueError("Probabilities must sum to 1.0")
    return WdlProbabilities(p_home=p_home, p_draw=p_draw, p_away=p_away)


def normalize_probability_triplet(
    p_home: float,
    p_draw: float,
    p_away: float,
) -> WdlProbabilities:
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
    home_draw = normalized_home + normalized_draw
    normalized_away = 1.0 - home_draw
    return validate_probability_triplet(normalized_home, normalized_draw, normalized_away)


def predicted_class_for(probabilities: WdlProbabilities) -> str:
    values = {
        "H": probabilities.p_home,
        "D": probabilities.p_draw,
        "A": probabilities.p_away,
    }
    return max(values, key=values.get)


def confidence_for(probabilities: WdlProbabilities) -> str:
    top_probability = max(probabilities.as_tuple())
    if top_probability >= 0.6:
        return "high"
    if top_probability >= 0.45:
        return "medium"
    return "low"


def entropy_for(probabilities: WdlProbabilities) -> float:
    return -sum(value * log(value) for value in probabilities.as_tuple() if value > 0)
