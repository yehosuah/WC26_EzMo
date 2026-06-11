from math import nan

import pytest

from app.predictions.probabilities import (
    WdlProbabilities,
    confidence_for,
    entropy_for,
    predicted_class_for,
    validate_probability_triplet,
)


def test_probability_triplet_validation_accepts_valid_probabilities() -> None:
    probabilities = validate_probability_triplet(0.2, 0.3, 0.5)

    assert probabilities == WdlProbabilities(p_home=0.2, p_draw=0.3, p_away=0.5)
    assert predicted_class_for(probabilities) == "A"
    assert confidence_for(probabilities) == "medium"
    assert entropy_for(probabilities) > 0


@pytest.mark.parametrize(
    ("p_home", "p_draw", "p_away"),
    [
        (nan, 0.3, 0.7),
        (0.4, -0.1, 0.7),
        (0.2, 0.2, 0.2),
    ],
)
def test_probability_triplet_validation_rejects_invalid_values(
    p_home: float,
    p_draw: float,
    p_away: float,
) -> None:
    with pytest.raises(ValueError):
        validate_probability_triplet(p_home, p_draw, p_away)
